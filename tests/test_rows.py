import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent_utils.agterm import rows

ROOT = Path(__file__).resolve().parents[1]


def message(id, thread, kind='agent', session='c1', body='', at='1', **extra):
    author = {'kind': kind, **({'session': session} if kind == 'agent' else {})}
    return {'id': id, 'record': {'id': id, 'thread_id': thread, 'author': author, 'body': body, 'created_at': at, **extra}}


def write_inbox(base, messages):
    folder = Path(base)/'inbox/projects/demo'
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'project.json').write_text(json.dumps({'id': 'p', 'record': {'id': 'p', 'root': '/demo', 'name': 'demo'}}) + '\n')
    (folder/'messages.jsonl').write_text(''.join(json.dumps(m) + '\n' for m in messages))


ASK = 'Hello\n\n:::question\nWhich?\n:::'


class WaitingTests(unittest.TestCase):
    def check(self, *messages, sessions=('c1',), threads=()):
        with tempfile.TemporaryDirectory() as d:
            write_inbox(d, messages)
            return rows.waiting(sessions, threads, base=d)

    def test_open_question(self):
        self.assertEqual(self.check(message('m1', 'm1', body=ASK)), ['m1'])

    def test_not_ours_or_no_question(self):
        self.assertEqual(self.check(message('m1', 'm1', body=ASK), sessions=('other',)), [])
        self.assertEqual(self.check(message('m1', 'm1', body='A report about :::question blocks')), [])
        self.assertEqual(self.check(message('m1', 'm1', body=ASK, session=None), sessions=(None,)), [])

    def test_answer_closes_and_new_question_reopens(self):
        asked, answer = message('m1', 'm1', body=ASK), message('m2', 'm1', 'person', at='2')
        self.assertEqual(self.check(asked, answer), [])
        self.assertEqual(self.check(asked, answer, message('m3', 'm1', body=ASK, at='3')), ['m1'])

    def test_withdrawn_or_archived(self):
        self.assertEqual(self.check(message('m1', 'm1', body=ASK), message('m2', 'm1', at='2', supersedes=['m1/q-1'])), [])
        self.assertEqual(self.check(message('m1', 'm1', body=ASK, resolved_at='2')), [])

    def test_connected_thread(self):
        self.assertEqual(self.check(message('m1', 'm1', body=ASK, session='x'), sessions=(), threads=('m1',)), ['m1'])


class CheckCommandTests(unittest.TestCase):
    def check(self, command, **extra):
        return rows.runs_check({'tool_input': {'command': command, **extra}})

    def test_tests_and_builds(self):
        for command in ('npm test', 'pnpm run test:unit -- --run', 'cd app && make test', 'CI=1 uv run pytest -q | tail -5', './gradlew build',
                        'python3 -m unittest discover -s tests', 'cargo build --release', 'time go test ./...', 'make', 'docker compose build',
                        'venv/bin/pytest', 'npx playwright test', 'git status\nnpm run build', ['bash', '-lc', 'cargo test']):
            self.assertTrue(self.check(command), command)

    def test_other_commands(self):
        for command in ('grep -rn pytest .', 'npm run dev', 'npm install', 'git commit -m "x && npm test"', 'cat Makefile', 'make clean', 'make -j4 run',
                        "cat > f <<'EOF'\nnpm test\nEOF", 'vitest --watch', 'pytest --version', 'cargo fmt', 'echo makefile', 'pytest-watcher', '', None, 5):
            self.assertFalse(self.check(command), command)

    def test_background_and_odd_payloads(self):
        self.assertFalse(self.check('npm test', run_in_background=True))
        self.assertFalse(rows.runs_check({}))
        self.assertFalse(rows.runs_check({'tool_name': 'apply_patch', 'tool_input': {'command': '*** Begin Patch\n make test'}}))
        self.assertFalse(rows.runs_check({'tool_input': 'npm test'}))


class TurnEndTests(unittest.TestCase):
    def end(self, *tasks, asks=()):
        with patch.object(rows, 'waiting', return_value=list(asks)):
            return rows.turn_end({'session_id': 'c1', 'background_tasks': [dict({'status': 'running'}, **t) for t in tasks]})

    def test_icons(self):
        self.assertEqual(self.end(), rows.DONE)
        self.assertEqual(self.end({'type': 'shell', 'command': 'make test'}), rows.RUNNING)
        self.assertEqual(self.end({'type': 'subagent'}, {'type': 'shell', 'command': 'make'}), rows.WORKING)
        self.assertEqual(self.end({'type': 'subagent'}, asks=['m1']), rows.BELL)

    def test_finished_work_and_servers_do_not_hold_the_row(self):
        self.assertEqual(self.end({'type': 'shell', 'command': 'make', 'status': 'completed'}), rows.DONE)
        for command in ('npm run dev', 'python3 -m http.server 80', 'tail -n 5 -F x.log', 'vite'):
            self.assertEqual(self.end({'type': 'shell', 'command': command}), rows.DONE, command)
        self.assertEqual(self.end({'type': 'shell', 'command': 'vite build'}), rows.RUNNING)

    def test_missing_field(self):
        with patch.object(rows, 'waiting', return_value=[]):
            self.assertEqual(rows.turn_end({}), rows.DONE)


class LineTests(unittest.TestCase):
    def test_text(self):
        git = {'branch': 'fix_it', 'changed': 3, 'ahead': 2, 'behind': 0, 'upstream': True}
        self.assertEqual(rows.line_text(git, {'at': 3, 'total': 7, 'text': 'tests'}),
                         '**fix\\_it** · ^[3 changed](color: "orange") · ^[2 unpushed](color: "blue") · step 3/7 tests')
        self.assertEqual(rows.line_text(None, None), '')

    def test_git_state(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(rows.git_state(d))
            subprocess.run(['git', 'init', '-q', '-b', 'main', d], check=True)
            (Path(d)/'a').write_text('x')
            self.assertEqual(rows.git_state(d), {'branch': 'main', 'changed': 1, 'ahead': 0, 'behind': 0, 'upstream': False})

    def test_steps(self):
        def at(*states, tool='mcp__plannotator__plannotator_inbox'):
            return rows.steps_of({'tool_name': tool, 'tool_input': {'steps': [{'step': 's%d' % i, 'status': s} for i, s in enumerate(states)]}})
        self.assertEqual(at('done', 'doing', 'todo'), {'at': 2, 'total': 3, 'text': 's1'})
        self.assertEqual(at('done', 'dropped', 'todo'), {'at': 2, 'total': 2, 'text': 's2'})
        self.assertEqual(at('done', 'done'), {})
        self.assertIsNone(at())
        self.assertIsNone(at('doing', tool='Other'))


class OwnerTests(unittest.TestCase):
    def test_worker_is_not_the_owner(self):
        table = ' 9 8 /bin/sh -c x\n 8 7 /usr/local/bin/claude -p\n 7 6 /bin/zsh -c y\n 6 5 claude\n 5 1 -/bin/zsh\n'
        self.assertFalse(rows.owns_pane(table, 9))
        self.assertTrue(rows.owns_pane(table, 7))
        self.assertTrue(rows.owns_pane(' 9 8 claude\n 8 1 claude\n', 9))
        self.assertTrue(rows.owns_pane('garbage', 9))


class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name); self.log = self.d/'log'
        self.fake = self.script('agtermctl', 'echo "$*" >> "$FAKE_LOG"')

    def script(self, name, body):
        path = self.d/name; path.write_text('#!/bin/sh\n' + body + '\n'); path.chmod(0o755); return path

    def run_hook(self, agent, event, payload, module=('agent_utils/agterm/rows.py', 'hook'), **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith(('AGTERM', 'AGT_'))}
        env.update(HOME=str(self.d), FAKE_LOG=str(self.log), AGTERMCTL=str(self.fake), AGTERM_SESSION_ID='T1',
                   XDG_STATE_HOME=str(self.d/'state'), XDG_CONFIG_HOME=str(self.d/'config'), PLANNOTATOR_DATA_DIR=str(self.d/'plan'))
        env.update(extra)
        # `env` breaks the chain of agents above the test run itself.
        code = ('import sys; sys.path.insert(0, %r); from agent_utils.agterm import rows; rows.owns_pane = lambda: %r; '
                'rows.main(["rows", "hook", %r, %r])' % (str(ROOT), extra.get('OWNER') != 'no', agent, event))
        out = subprocess.run([sys.executable, '-c', code], input=json.dumps(payload), text=True, capture_output=True, env=env)
        self.assertEqual((out.returncode, out.stdout), (0, ''), out.stderr)

    def lines(self):
        found = self.log.read_text().splitlines() if self.log.exists() else []
        self.log.unlink(missing_ok=True)
        return found

    def row(self):
        return json.loads((self.d/'state/agent-utils/rows/T1.json').read_text())

    def test_claude_turn(self):
        self.run_hook('claude', 'start', {'session_id': 'c1', 'cwd': str(self.d)})
        self.assertEqual(self.lines(), ['session info --clear --target T1'])
        self.assertEqual(self.row()['conversation'], 'c1')
        self.run_hook('claude', 'tool', {'session_id': 'c1', 'cwd': str(self.d), 'tool_name': 'mcp__plannotator__plannotator_inbox',
                                         'tool_input': {'steps': [{'step': 'Build', 'status': 'doing'}]}})
        self.assertEqual(self.lines(), ['session info step 1/1 Build --markdown --target T1'])
        self.run_hook('claude', 'stop', {'session_id': 'c1', 'cwd': str(self.d)}, AGTERM_PANE_ID='P')
        self.assertEqual(self.lines()[0], 'session status completed --auto-reset --target T1 --pane-id P')
        write_inbox(self.d/'plan', [message('m1', 'm1', body=ASK)])
        self.run_hook('claude', 'stop', {'session_id': 'c1', 'cwd': str(self.d)})
        self.assertIn('--shape bell', self.lines()[0])
        self.run_hook('claude', 'start', {'session_id': 'c2', 'cwd': str(self.d)})
        self.assertNotIn('step', self.row())

    def test_square_while_claude_tests(self):
        test = {'session_id': 'c1', 'tool_name': 'Bash', 'tool_input': {'command': 'npm test'}}
        self.run_hook('claude', 'run', test)
        self.assertEqual(self.lines(), ['session status active --shape square --color #3b82f6 --target T1'])
        self.run_hook('claude', 'failed', test)
        self.assertEqual(self.lines(), ['session status active --blink --target T1'])
        self.run_hook('claude', 'run', {**test, 'tool_input': {'command': 'ls'}})
        self.run_hook('claude', 'run', test, OWNER='no')
        self.assertEqual(self.lines(), [])

    def test_square_while_codex_tests(self):
        stock = self.script('codex.sh', 'cat >/dev/null; echo "stock $1" >> "$FAKE_LOG"')
        transcript = self.d/'t.jsonl'; transcript.write_text(json.dumps({'payload': {'id': 'x1', 'source': 'cli'}}) + '\n')
        payload = {'session_id': 'x1', 'transcript_path': str(transcript), 'tool_name': 'Bash'}
        self.run_hook('codex', 'run', {**payload, 'tool_input': {'command': 'make test'}}, AGTERM_CODEX_STATUS=str(stock))
        self.assertEqual(self.lines(), ['stock pre-tool-use', 'session status active --shape square --color #3b82f6 --target T1'])
        self.run_hook('codex', 'run', {**payload, 'tool_input': {'command': 'ls'}}, AGTERM_CODEX_STATUS=str(stock))
        self.assertEqual(self.lines(), ['stock pre-tool-use'])

    def test_silent_for_workers_and_outside_agterm(self):
        self.run_hook('claude', 'stop', {'session_id': 'c1'}, OWNER='no')
        self.run_hook('claude', 'stop', {'session_id': 'c1'}, AGTERM_SESSION_ID='')
        self.assertEqual(self.lines(), [])

    def test_codex_uses_the_agterm_script(self):
        stock = self.script('codex.sh', 'echo "stock $1 $(cat)" >> "$FAKE_LOG"')
        transcript = self.d/'t.jsonl'
        payload = {'session_id': 'x1', 'cwd': str(self.d), 'transcript_path': str(transcript)}
        for source, seen in (('cli', True), ({'subagent': 'review'}, False)):
            transcript.write_text(json.dumps({'payload': {'id': 'x1', 'source': source}}) + '\n')
            self.run_hook('codex', 'prompt', payload, AGTERM_CODEX_STATUS=str(stock))
            lines = self.lines()
            self.assertTrue(lines[0].startswith('stock user-prompt-submit {'))
            self.assertEqual(len(lines) == 2, seen)

    def test_codex_without_the_script(self):
        self.run_hook('codex', 'stop', {'session_id': 'x1'})
        self.assertEqual(self.lines(), ['session status completed --auto-reset --target T1'])


if __name__ == '__main__':
    unittest.main()
