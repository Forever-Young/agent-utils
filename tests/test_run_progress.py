import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agent_utils.agterm.progress import Meter

ROOT = Path(__file__).resolve().parents[1]


class MeterTests(unittest.TestCase):
    def read(self, *chunks):
        meter = Meter()
        for chunk in chunks:
            meter.feed(chunk)
        return meter.percent

    def test_reads(self):
        self.assertEqual(self.read(b'tests/a.py ....  [ 45%]\n'), 45)
        self.assertEqual(self.read(b'\x1b[32m 60%|####  | '), 60)
        self.assertEqual(self.read(b'[12/80] a.o\n', b'[40/80] b.o\n'), 50)
        self.assertEqual(self.read(b'[ 4', b'5%]'), 45)

    def test_does_not_guess(self):
        for text in (b'2026/12/29 started', b'Coverage 85%', b'score 3/4', b'a/1/2/b', b'9/3 9/3'):
            self.assertIsNone(self.read(text), text)


class RunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name); self.log = self.d/'log'
        fake = self.d/'agtermctl'; fake.write_text('#!/bin/sh\necho "$*" >> "$FAKE_LOG"\n'); fake.chmod(0o755)
        self.base = {k: v for k, v in os.environ.items() if not k.startswith(('AGTERM', 'AGT_', 'CLAUDE', 'CODEX', 'AGENT_UTILS'))}
        self.base.update(FAKE_LOG=str(self.log), AGTERMCTL=str(fake), XDG_STATE_HOME=str(self.d/'state'))

    def run_it(self, *argv, session='T1', **env):
        full = dict(self.base, **env, **({'AGTERM_SESSION_ID': session} if session else {}))
        out = subprocess.run([sys.executable, '-m', 'agent_utils.entry', 'agterm', 'run', '--', *argv], cwd=ROOT,
                             env=full, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        return out, self.log.read_text().splitlines() if self.log.exists() else []

    def test_success_keeps_streams_apart(self):
        out, calls = self.run_it('sh', '-c', 'printf "one\\ntwo"; printf err >&2')
        self.assertEqual((out.returncode, out.stdout, out.stderr), (0, b'one\ntwo', b'err'))
        self.assertIn('--shape square', calls[0])
        self.assertIn('session progress indeterminate --target T1', calls)
        self.assertEqual(calls[-2:], ['session progress clear --target T1', 'session status completed --auto-reset --target T1'])

    def test_failure(self):
        out, calls = self.run_it('sh', '-c', 'exit 3')
        self.assertEqual(out.returncode, 3); self.assertIn('--shape triangle', calls[-1])
        self.assertEqual(self.run_it('sh', '-c', 'kill -9 $$')[0].returncode, 137)

    def test_agent_goes_on(self):
        self.assertEqual(self.run_it('false', CLAUDECODE='1')[1][-1], 'session status active --blink --target T1')

    def test_large_output_is_complete(self):
        self.assertEqual(len(self.run_it('sh', '-c', 'head -c 3000000 /dev/zero')[0].stdout), 3000000)

    def test_background_child_does_not_hang_it(self):
        self.assertEqual(self.run_it('sh', '-c', 'sleep 20 & echo hi')[0].stdout, b'hi\n')

    def test_outside_agterm_and_errors(self):
        out, calls = self.run_it('echo', 'hi', session=None)
        self.assertEqual((out.stdout, calls), (b'hi\n', []))
        self.assertEqual(self.run_it('no-such-command-here')[0].returncode, 127)


if __name__ == '__main__':
    unittest.main()
