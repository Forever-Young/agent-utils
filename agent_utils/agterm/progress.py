"""`agents agterm run -- COMMAND`: show a test run or a build on the session's sidebar row.

The row gets a blue square and a progress bar while the command runs: a percentage when
the output has `[ 45%]`, `45%|` or a counter such as `12/80`, else a moving bar. A failure
in your own shell leaves a red triangle, a success the usual finished star. Inside an agent
the row goes back to "working", since the agent goes on. Output, input and the exit code
are the command's own; outside agterm the command simply runs.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

from ..core.paths import state_dir
from . import rows
from .names import detect

BEAT = 5  # agterm drops a bar 15 seconds after its last update
ANSI = re.compile(rb'\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)')
PERCENT = re.compile(rb'\[\s*(\d{1,3})%\]|(\d{1,3})%\|')
COUNT = re.compile(rb'(?<![\d/.\w-])(\d+)\s?/\s?(\d+)(?![\d/.\w-])')


class Meter:
    """Reads a percentage out of command output; None until it is sure."""
    def __init__(self):
        self.percent, self.total, self.tail = None, None, b''

    def feed(self, data):
        text = ANSI.sub(b'', self.tail + data)
        self.tail = data[-64:] if len(data) >= 64 else (self.tail + data)[-64:]
        shown = [int(a or b) for a, b in PERCENT.findall(text)]
        if shown:
            if shown[-1] <= 100:
                self.percent = shown[-1]
            return
        for done, total in ((int(a), int(b)) for a, b in COUNT.findall(text)):
            if total < 2 or done > total:
                continue
            # One "3/4" may be a date or a ratio; the same total with a new count is a counter.
            if self.total and self.total[1] == total and self.total[0] != done:
                self.percent = done*100//total
            self.total = (done, total)


class Bar(threading.Thread):
    def __init__(self, meter):
        super().__init__(daemon=True)
        self.meter, self.stop = meter, threading.Event()

    def show(self):
        percent = self.meter.percent
        rows.ctl('session', 'progress', *(['indeterminate'] if percent is None else ['set', str(percent)]))

    def run(self):
        shown, beat = object(), 0
        while not self.stop.is_set():
            if self.meter.percent != shown or time.monotonic()-beat >= BEAT:
                shown, beat = self.meter.percent, time.monotonic()
                self.show()
            self.stop.wait(1)


def run_piped(argv, seen):
    """Child with its own stdout and stderr pipes, so redirects keep their meaning."""
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    last = [time.monotonic()]

    def copy(source, target):
        while True:
            data = os.read(source.fileno(), 65536)
            if not data:
                return
            last[0] = time.monotonic()
            seen(data)
            try:
                target.write(data)
                target.flush()
            except BrokenPipeError:
                # The reader is gone (`| head`): stop the command, as a plain pipe would.
                proc.send_signal(signal.SIGPIPE)
                return
            last[0] = time.monotonic()
    threads = [threading.Thread(target=copy, args=pair, daemon=True)
               for pair in ((proc.stdout, sys.stdout.buffer), (proc.stderr, sys.stderr.buffer))]
    for thread in threads:
        thread.start()
    code = wait(proc)
    # A background child may keep the pipes open: stop once the output has been quiet for a second.
    while any(t.is_alive() for t in threads) and time.monotonic()-last[0] < 1:
        time.sleep(0.02)
    return code


def wait(proc):
    """The terminal sends Ctrl+C to the command as well; it decides how to end."""
    previous = {signal.SIGINT: signal.signal(signal.SIGINT, signal.SIG_IGN),
                signal.SIGTERM: signal.signal(signal.SIGTERM, lambda *_: proc.terminate())}
    try:
        return proc.wait()
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def run_terminal(argv, seen):
    """Child in its own terminal, so it keeps colors and line editing."""
    import fcntl
    import pty
    import termios
    holder = {}

    def resize(*_):
        try:
            size = fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b'\0'*8)
            fcntl.ioctl(holder['fd'], termios.TIOCSWINSZ, size)
        except (OSError, KeyError):
            pass

    def read(fd):
        if 'fd' not in holder:
            holder['fd'] = fd
            resize()
        data = os.read(fd, 65536)
        seen(data)
        return data
    previous = signal.signal(signal.SIGWINCH, resize)
    try:
        result = pty.spawn(argv, read)
    finally:
        signal.signal(signal.SIGWINCH, previous)
    return -os.WTERMSIG(result) if os.WIFSIGNALED(result) else os.WEXITSTATUS(result)


def command(argv):
    p = argparse.ArgumentParser(prog='agents agterm run', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--log', action='store_true', help='also save the output and show it live in a companion row')
    p.add_argument('argv', nargs=argparse.REMAINDER, metavar='-- COMMAND', help='the command and its arguments')
    a = p.parse_args(argv)
    argv = a.argv[1:] if a.argv[:1] == ['--'] else a.argv
    if not argv:
        raise ValueError('run needs a command: agents agterm run -- make test')
    if not shutil.which(argv[0]):
        print('agents agterm run: command not found: ' + argv[0], file=sys.stderr)
        return 127
    if not os.environ.get('AGTERM_SESSION_ID'):
        os.execvp(argv[0], argv)
    meter, log = Meter(), None
    if a.log:
        folder = state_dir()/'runs'
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = folder/(os.environ['AGTERM_SESSION_ID'] + '.log')
        log = path.open('wb')
        from .keys import open_companion
        try:
            open_companion('log', str(path), name='log: ' + Path(argv[0]).name)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print('agents agterm run: no log companion: %s' % exc, file=sys.stderr)

    def seen(data):
        meter.feed(data)
        if log:
            log.write(data)
            log.flush()
    in_agent = detect()[0]
    rows.status(rows.RUNNING)
    bar = Bar(meter)
    bar.start()
    try:
        code = (run_terminal if sys.stdin.isatty() and sys.stdout.isatty() else run_piped)(argv, seen)
    finally:
        bar.stop.set()
        bar.join(6)
        rows.ctl('session', 'progress', 'clear')
        if log:
            log.close()
    rows.status(rows.WORKING if in_agent else rows.FAILED if code else rows.DONE)
    return 128-code if code < 0 else code
