"""Opt-in agterm row status and hotkeys. Preview by default; --apply writes, --remove undoes.

- Claude (~/.claude/settings.json): the line under the row, the test and build icon, and the end-of-turn icon. The Stop entry of agterm's own
  status hooks is replaced, since it always says "completed"; --remove puts it back.
- Codex (~/.codex/hooks.json): working, waiting and finished through agterm's Codex script, the bell and the line.
  Trust the hooks once with /hooks in Codex.
- agterm (~/.config/agterm/keymap.conf): a marked block with Cmd+Shift+I (Inbox thread) and Ctrl+Shift+E (recent sessions).
Kiro has the same icon and line through scripts/configure-kiro.py.

Each changed file is backed up beside itself; only our own entries are added or removed.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

from ..agents import agent_executable
from .paths import package_dir

MARK = 'agent_utils/agterm/rows.py'
STOCK = '.config/agterm/agent-status/'
STOCK_STOP = re.compile(r'agterm-(claude|agent)-status\.sh\W+completed\b')
CODEX_STOCK = 'agterm-codex-status.sh'
# Only tools that change files, run commands or write to the Inbox can change the line.
TOOLS = 'Bash|Edit|MultiEdit|Write|NotebookEdit|mcp__.*plannotator.*'
CLAUDE = {'SessionStart': ('start', None, False), 'UserPromptSubmit': ('prompt', None, True), 'PostToolUse': ('tool', TOOLS, True),
          'PreToolUse': ('run', 'Bash', False), 'PostToolUseFailure': ('failed', 'Bash', False),
          'Stop': ('stop', None, False), 'SessionEnd': ('end', None, False)}
CODEX = {'SessionStart': ('start', None, False), 'UserPromptSubmit': ('prompt', None, False), 'PreToolUse': ('run', None, False),
         'PostToolUse': ('tool', None, False), 'Stop': ('stop', None, False)}
CODEX_DIRECT = {'PermissionRequest': 'permission-request'}
BEGIN, END = '# BEGIN agent-utils hotkeys', '# END agent-utils hotkeys'
KEYS = (('Inbox thread', 'cmd+shift+i', 'inbox'), ('Recent sessions', 'ctrl+shift+e', 'recent'))


def group(command, matcher=None, background=False, timeout=15):
    return {**({'matcher': matcher} if matcher else {}),
            'hooks': [{'type': 'command', 'command': command, **({'async': True} if background else {}), 'timeout': timeout}]}


def without(groups, ours):
    """Groups with the hooks that match removed; a group left empty goes."""
    kept = []
    for item in groups:
        hooks = [h for h in item.get('hooks', []) if not ours(h.get('command', ''))]
        if hooks or not item.get('hooks'):
            kept.append(item if len(hooks) == len(item.get('hooks', [])) else {**item, 'hooks': hooks})
    return kept


def merge(text, agent, script, home, remove):
    data = json.loads(text) if text else {}
    hooks = data.setdefault('hooks', {})
    stock = home/STOCK
    had = any(MARK in h.get('command', '') for groups in hooks.values() for g in groups for h in g.get('hooks', []))
    if remove and not had:
        return text
    for event in list(hooks):
        hooks[event] = without(hooks[event], lambda c: MARK in c or (agent == 'codex' and CODEX_STOCK in c)
                               or (agent == 'claude' and event == 'Stop' and not remove and STOCK_STOP.search(c)))
        if not hooks[event]:
            del hooks[event]

    def add(event, item):
        hooks.setdefault(event, []).append(item)
    if remove:
        # Older than ours or not, agterm's own "completed" entry belongs there when its script is installed.
        if agent == 'claude' and (stock/'agterm-claude-status.sh').exists() and \
                not any(STOCK_STOP.search(h.get('command', '')) for g in hooks.get('Stop', []) for h in g.get('hooks', [])):
            add('Stop', group("'%s' completed --auto-reset" % (stock/'agterm-claude-status.sh'), timeout=5))
    else:
        for event, (kind, matcher, background) in (CLAUDE if agent == 'claude' else CODEX).items():
            add(event, group(shlex.join([sys.executable, str(script), 'hook', agent, kind]), matcher, background))
        if agent == 'codex' and (stock/CODEX_STOCK).exists():
            for event, kind in CODEX_DIRECT.items():
                add(event, group(shlex.join([str(stock/CODEX_STOCK), kind]), timeout=5))
    if not hooks:
        data.pop('hooks')
    return json.dumps(data, indent=2, ensure_ascii=False) + '\n'


def launcher(home):
    installed = home/'.bin/agents'
    return str(installed) if installed.exists() else shutil.which('agents') or str(installed)


def merge_keys(text, home, remove):
    """(new text, chords skipped because another line uses them)."""
    kept = re.sub(r'\n?%s\n.*?%s\n' % (re.escape(BEGIN), re.escape(END)), '', text, flags=re.S)
    if remove:
        return kept, []
    used = [line for line in kept.splitlines() if line.strip() and not line.lstrip().startswith('#')]
    lines, skipped = [], []
    for name, chord, key in KEYS:
        if any(re.search(r'(^|[\s|])%s($|[\s|])' % re.escape(chord), line) for line in used):
            skipped.append(chord)
            continue
        lines.append('command "%s" %s --error-hud %s agterm key %s' % (name, chord, shlex.quote(launcher(home)), key))
    if not lines:
        return kept, skipped
    return kept + ('' if not kept or kept.endswith('\n') else '\n') + '\n'.join(['', BEGIN, *lines, END]) + '\n', skipped


def status(home):
    """True when the hotkeys or the Claude or Codex hooks are present."""
    home = Path(home)
    for rel, mark in (('.claude/settings.json', MARK), ('.codex/hooks.json', MARK), ('.config/agterm/keymap.conf', BEGIN)):
        path = home/rel
        if path.is_file() and mark in path.read_text(errors='replace'):
            return True
    return False


def make_plan(home, script, remove, every=False):
    """([(path, new text)], notes)."""
    plan, notes = [], []
    for agent, rel in (('claude', '.claude/settings.json'), ('codex', '.codex/hooks.json')):
        path = home/rel
        if not (path.exists() or (not remove and (every or agent_executable(agent)))):
            continue
        old = path.read_text() if path.exists() else ''
        new = merge(old, agent, script, home, remove)
        if new != old:
            plan.append((path, new))
    keymap = home/'.config/agterm/keymap.conf'
    if keymap.exists() or (keymap.parent.is_dir() and not remove):
        old = keymap.read_text() if keymap.exists() else ''
        new, skipped = merge_keys(old, home, remove)
        notes += ['Hotkey %s is already used in keymap.conf; left alone.' % chord for chord in skipped]
        if new != old:
            plan.append((keymap, new))
    return plan, notes


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--apply', action='store_true'); p.add_argument('--remove', action='store_true')
    p.add_argument('--home', type=Path, default=Path.home())
    p.add_argument('--all', action='store_true', help='configure agents even when their executable is not found')
    a = p.parse_args(argv); home = a.home.expanduser()
    script = package_dir(home)/'agterm/rows.py'
    plan, notes = make_plan(home, script, a.remove, a.all)
    print('\n'.join(notes + ['Write  %s' % path for path, _ in plan] or ['Nothing to remove.' if a.remove else 'Already up to date.']))
    if not plan:
        return 0
    if not script.exists(): print('Warning: %s not found; run scripts/install.py --apply first.' % script)
    if not a.apply:
        print('Preview only; rerun with --apply.'); return 0
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    for path, new in plan:
        mode = None
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + '.backup-' + stamp)); mode = path.stat().st_mode & 0o777
        path.parent.mkdir(parents=True, exist_ok=True)
        real = path.resolve()  # keep a symlinked settings file a symlink
        tmp = real.with_name('.' + real.name + '.tmp'); tmp.write_text(new)
        if mode is not None: tmp.chmod(mode)
        tmp.replace(real)
    if any(path.name == 'keymap.conf' for path, _ in plan) and home == Path.home() and shutil.which('agtermctl'):
        sock = os.environ.get('AGTERM_SOCKET')
        subprocess.run(['agtermctl', 'keymap', 'reload'] + (['--socket', sock] if sock else []), timeout=10)
    print('Applied. Restart agent sessions to load the hooks. In Codex, trust the new hooks once with /hooks.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
