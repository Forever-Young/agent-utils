"""Commands for agterm hotkeys and companion rows.

agents agterm key inbox     go to the selected session's Plannotator Inbox thread, and back
agents agterm key recent    show only sessions active in the last half hour, and back
agents agterm companion log|url|plan VALUE    open a log, a dev server or a plan under a session
"""
import argparse
import fcntl
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

from ..core.paths import state_dir
from . import rows

RECENT = 'recent'
MINUTES = 30
REFRESH = 10


def agterm():
    from ..cli import Agterm
    return Agterm()


def gui_path():
    """A hotkey runs with the app's short PATH; add where these tools usually live."""
    extra = [str(Path.home()/'.local/bin'), '/opt/homebrew/bin', '/usr/local/bin', '/Applications/agterm.app/Contents/MacOS']
    have = os.environ.get('PATH', '').split(os.pathsep)
    os.environ['PATH'] = os.pathsep.join(have + [p for p in extra if p not in have])


def read_tree(ag, window=None):
    result = ag.call('tree', *(['--window', window] if window else []), json_result=True)
    return result.get('tree', result)


def sessions(tree):
    return [s for w in tree.get('workspaces', []) for s in w.get('sessions', [])]


def find(tree, session):
    node = next((s for s in sessions(tree) if s['id'].lower() == (session or '').lower()), None)
    if not node:
        raise ValueError('Session not found in this window: %s' % session)
    return node


# ---------------------------------------------------------------- Inbox

THREAD = re.compile(r'^https?://(?:localhost|127\.0\.0\.1)(?::\d+)?/?#thread=(msg_[A-Za-z0-9]+)$')


def page_url(node):
    return next((o['page'] for o in node.get('htmlOverlays') or [] if o.get('page')), '')


def inbox_page(node, base):
    """(is an Inbox page, thread id or None, address is current)."""
    url = page_url(node)
    match = THREAD.match(url)
    if match:
        return True, match.group(1), url.startswith(base + '/')
    return url.rstrip('/#') == base, None, True


def identities(node):
    """Agent session ids that belong to this row, and Inbox threads connected to them."""
    found = {rows.load_row(node['id']).get('conversation')}
    from .state import locked_registry
    with locked_registry() as registry:
        found |= {r.get('conversation_id') for r in registry.get('sessions', {}).values() if r.get('terminal_id') == node['id']}
    words = list(node.get('foreground') or [])
    try:
        words += shlex.split(node.get('restoreCommand') or '')
    except ValueError:
        pass
    found |= {b for a, b in zip(words, words[1:]) if a in ('--session-id', '--resume', 'resume')}
    from ..plannotator import relay
    with relay.locked() as data:
        kiro = {sid for sid, s in data['sessions'].items() if s.get('agterm_session') == node['id']}
        threads = {t for t, connected in data['threads'].items() if kiro & set(connected)}
    found |= kiro | {'kiro-' + sid for sid in kiro}
    return found - {None}, threads


def newest_thread(node, found, also=()):
    ids, connected = identities(node)
    for thread in found:  # newest first
        if not thread['resolved'] and (thread['thread_id'] in connected | set(also)
                                       or ids & {s['session'] for s in thread['sessions']}):
            return thread['thread_id']
    return None


def inbox_key(ag, session, window, base=None, found=None):
    from ..plannotator import inbox
    if base is None:
        base = (inbox._status().get('url') or '').rstrip('/')
        if not base:
            raise ValueError('The Plannotator Inbox is not running')
    tree = read_tree(ag, window)
    scope = ['--window', window] if window else []
    node = find(tree, session)
    is_page, _, current = inbox_page(node, base)
    if is_page and current and node.get('parent'):
        ag.call('session', 'select', '--target', node['parent'], *scope)
        return 'back'
    parent = find(tree, node['parent']) if node.get('parent') else node
    pages = {}
    for child in sessions(tree):
        if child.get('parent') == parent['id']:
            yes, thread, current = inbox_page(child, base)
            if yes:
                pages.setdefault(thread, []).append((child['id'], current))

    def show(thread, follow):
        url = base + '/' + ('#thread=' + thread if thread else '')
        ag.call('session', 'overlay', 'open', '--url', url, '--companion', '--js', '--navigation',
                *(['--follow'] if follow else []), '--target', parent['id'], *scope)
    threads = inbox.all_threads(inbox.data_dir()) if found is None else found
    threads = sorted(threads, key=lambda t: t['last_at'] or '', reverse=True)
    wanted = newest_thread(parent, threads, also=[t for t in pages if t]) or next((t for t in pages if t), None)
    good = next((i for i, current in pages.get(wanted, []) if current), None)
    if good:
        ag.call('session', 'select', '--target', good, *scope)
    else:
        show(wanted, True)
    # Pages saved with an old Inbox port never load again: replace them.
    for thread, children in pages.items():
        broken = [i for i, current in children if not current]
        if broken and thread != wanted and len(broken) == len(children):
            show(thread, False)
        for child in broken:
            ag.call('session', 'close', '--target', child, *scope)
    return wanted or 'home'


# ---------------------------------------------------------------- recent sessions

def recent_ids(tree, now=None, minutes=MINUTES):
    cutoff = (time.time() if now is None else now) - minutes*60
    return [s['id'] for s in sessions(tree)
            if (s.get('status') or 'idle') != 'idle' or (s.get('statusSince') or 0) >= cutoff]


def recent_key(ag, window, spawn=subprocess.Popen):
    scope = ['--window', window] if window else []
    tree = read_tree(ag, window)
    if tree.get('activeProjection') == RECENT:
        ag.call('sidebar', 'mode', 'tree', *scope)
        return 'all'
    ag.call('sidebar', 'projection', 'set', RECENT, *recent_ids(tree), *scope)
    ag.call('sidebar', 'projection', 'show', RECENT, *scope)
    root = str(Path(__file__).resolve().parents[2])
    spawn([sys.executable, '-m', 'agent_utils.entry', 'agterm', 'key', 'recent', '--keep', *scope],
          env=dict(os.environ, PYTHONPATH=root), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL, start_new_session=True)
    return RECENT


def keep_recent(ag, window, sleep=time.sleep):
    """Keep the shown list current until the view is left. One process per window."""
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder/('recent-%s.lock' % re.sub(r'[^A-Za-z0-9-]', '', window or 'active'))).open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        scope, shown = ['--window', window] if window else [], None
        while True:
            sleep(REFRESH)
            try:
                tree = read_tree(ag, window)
                if tree.get('activeProjection') != RECENT:
                    return
                ids = recent_ids(tree)
                if ids != shown:
                    ag.call('sidebar', 'projection', 'set', RECENT, *ids, *scope)
                    shown = ids
            except (OSError, ValueError, subprocess.SubprocessError):
                return  # the window or agterm is gone


# ---------------------------------------------------------------- companions

def companion_argv(kind, value, target, name=None, show=False):
    """The agtermctl call that opens VALUE under the target session."""
    if kind == 'url':
        if not re.match(r'^https?://\S+$', value):
            raise ValueError('companion url needs an http or https address')
        page = ['--url', value, '--js', '--navigation']
    else:
        path = Path(value).expanduser().resolve()
        if not path.is_file():
            raise ValueError('File not found: %s' % path)
        if kind == 'log':
            return ['session', 'new', '--parent', target, '--name', name or 'log: ' + path.name, '--cwd', str(path.parent),
                    '--command', shlex.join(['/usr/bin/tail', '-n', '500', '-F', str(path)])] + ([] if show else ['--no-select'])
        suffix = path.suffix.lower()
        if suffix not in ('.md', '.markdown', '.html', '.htm'):
            raise ValueError('companion plan needs a Markdown or HTML file')
        page = (['--markdown', str(path), '--navigation'] if suffix.startswith('.m') else ['--html', str(path)])
    return ['session', 'overlay', 'open', *page, '--companion', '--target', target] + (['--follow'] if show else [])


def open_companion(kind, value, target=None, window=None, name=None, show=False, ag=None):
    """Open it, or go to the one that is already there. Returns the row id."""
    ag = ag or agterm()
    target = target or os.environ.get('AGTERM_SESSION_ID') or os.environ.get('AGT_SESSION_ID')
    if not target:
        raise ValueError('No session: run inside agterm or pass --target')
    window = window or os.environ.get('AGTERM_WINDOW_ID') or os.environ.get('AGT_WINDOW_ID')
    scope = ['--window', window] if window else []
    argv = companion_argv(kind, value, target, name, show)
    label = argv[argv.index('--name')+1] if '--name' in argv else None
    file = None if kind == 'url' else str(Path(value).expanduser().resolve())
    for child in sessions(read_tree(ag, window)):
        if child.get('parent') != target:
            continue
        same = child.get('name') == label if label else page_url(child).split('://')[-1] in (value.split('://')[-1], file)
        if same:
            if show:
                ag.call('session', 'select', '--target', child['id'], *scope)
            return child['id']
    return ag.call(*argv, *scope)


def key_command(argv):
    p = argparse.ArgumentParser(prog='agents agterm key', description='What an agterm hotkey runs, for the session it was pressed in')
    p.add_argument('key', choices=['inbox', 'recent'])
    p.add_argument('--target', help='session id; default: the session the hotkey was pressed in')
    p.add_argument('--window', help='window id; default: the window the hotkey was pressed in')
    p.add_argument('--keep', action='store_true', help='recent: keep the shown list current (started by the hotkey itself)')
    a = p.parse_args(argv)
    gui_path()
    window = a.window or os.environ.get('AGT_WINDOW_ID') or os.environ.get('AGTERM_WINDOW_ID')
    ag = agterm()
    if a.key == 'recent':
        if a.keep:
            keep_recent(ag, window)
        else:
            recent_key(ag, window)
        return 0
    session = a.target or os.environ.get('AGT_SESSION_ID') or os.environ.get('AGTERM_SESSION_ID')
    if not session:
        raise ValueError('No session: press the key in agterm or pass --target')
    inbox_key(ag, session, window)
    return 0


def companion_command(argv):
    p = argparse.ArgumentParser(prog='agents agterm companion', description='Open a page or a log as a row under a session')
    p.add_argument('kind', choices=['log', 'url', 'plan'], help='log: follow a file; url: a dev server or web page; plan: a Markdown or HTML file')
    p.add_argument('value', help='the file or the address')
    p.add_argument('--target', help='parent session id; default: this session')
    p.add_argument('--window', help='window id of the parent session')
    p.add_argument('--name', help='log: name of the row')
    p.add_argument('--show', action='store_true', help='go to the new row; default: open it quietly')
    a = p.parse_args(argv)
    print(open_companion(a.kind, a.value, a.target, a.window, a.name, a.show))
    return 0
