import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1]/'scripts/configure-agterm-rows.py'
OTHER = {'hooks': [{'type': 'command', 'command': 'other-tool'}]}


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.home = Path(tmp.name)
        scripts = self.home/'.config/agterm/agent-status'; scripts.mkdir(parents=True)
        for name in ('agterm-claude-status.sh', 'agterm-codex-status.sh'):
            (scripts/name).touch()
        self.stop = {'hooks': [{'type': 'command', 'command': "'%s/agterm-claude-status.sh' completed --auto-reset" % scripts, 'timeout': 5}]}
        self.claude, self.codex = self.home/'.claude/settings.json', self.home/'.codex/hooks.json'
        self.keymap = self.home/'.config/agterm/keymap.conf'
        for path, data in ((self.claude, {'model': 'é', 'hooks': {'Stop': [OTHER, self.stop]}}), (self.codex, {'hooks': {'Stop': [OTHER]}})):
            path.parent.mkdir(); path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
        self.claude.chmod(0o600)
        self.keymap.write_text('map ctrl+shift+c clear_status\n')
        self.before = [p.read_text() for p in (self.claude, self.codex, self.keymap)]

    def run_it(self, *args):
        out = subprocess.run([sys.executable, str(SCRIPT), '--home', str(self.home), *args], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def now(self):
        return [p.read_text() for p in (self.claude, self.codex, self.keymap)]

    def test_preview_apply_repeat_and_undo(self):
        self.assertIn('Preview only', self.run_it()); self.assertEqual(self.now(), self.before)
        self.run_it('--apply')
        hooks = json.loads(self.claude.read_text())['hooks']
        stop = [h['command'] for g in hooks['Stop'] for h in g['hooks']]
        self.assertEqual(stop[0], 'other-tool'); self.assertEqual(len(stop), 2); self.assertTrue(stop[1].endswith('rows.py hook claude stop'))
        self.assertTrue(hooks['PostToolUse'][0]['hooks'][0]['async'])
        self.assertEqual([hooks[e][0]['matcher'] for e in ('PreToolUse', 'PostToolUseFailure')], ['Bash', 'Bash'])
        self.assertEqual(self.claude.stat().st_mode & 0o777, 0o600); self.assertIn('é', self.claude.read_text())
        codex = json.loads(self.codex.read_text())['hooks']
        self.assertEqual(set(codex), {'SessionStart', 'UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'PermissionRequest', 'Stop'})
        self.assertEqual(codex['Stop'][0], OTHER)
        self.assertEqual(len(codex['PreToolUse']), 1); self.assertIn('rows.py hook codex run', codex['PreToolUse'][0]['hooks'][0]['command'])
        self.assertIn('cmd+shift+i --error-hud', self.keymap.read_text())
        self.assertIn('Already up to date', self.run_it('--apply'))
        self.run_it('--apply', '--remove'); self.assertEqual(self.now(), self.before)
        self.assertIn('Nothing to remove', self.run_it('--apply', '--remove'))

    def test_used_chord_is_left_alone(self):
        self.keymap.write_text('map cmd+shift+i toggle_split\n')
        self.assertIn('cmd+shift+i is already used', self.run_it('--apply'))
        self.assertNotIn('key inbox', self.keymap.read_text()); self.assertIn('key recent', self.keymap.read_text())


if __name__ == '__main__':
    unittest.main()
