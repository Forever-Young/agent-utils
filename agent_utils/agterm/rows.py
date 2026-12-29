"""What an agterm sidebar row says about its agent: status icon, Git line and plan step.

`rows.py hook AGENT EVENT` runs from agent hooks (stdin JSON) and:

- remembers which conversation the row shows, so the Inbox hotkey finds its threads;
- writes the line under the row: branch, changed files, unpushed commits, plan step;
- at the end of a Claude turn picks the icon: a violet bell when a question of this
  conversation waits in the Plannotator Inbox, still active while background work runs,
  else completed;
- shows a blue square while the agent runs tests or a build;
- for Codex, passes each event to agterm's own Codex status script first.

Hooks print nothing, always exit 0 and do nothing outside agterm or in an agent that
another agent started in the same pane.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = 'agent_utils.agterm'

from ..core.files import atomic_write
from ..core.paths import state_dir

SAFE_ID = re.compile(r'^[A-Za-z0-9._-]{1,128}$')
BELL = ['blocked', '--shape', 'bell', '--color', '#a78bfa']
RUNNING = ['active', '--shape', 'square', '--color', '#3b82f6']
FAILED = ['blocked', '--shape', 'triangle', '--color', '#ef4444', '--auto-reset']
WORKING = ['active', '--blink']
DONE = ['completed', '--auto-reset']
APP_CTL = '/Applications/agterm.app/Contents/MacOS/agtermctl'
AGENT_NAMES = {'claude', 'codex', 'kimi', 'opencode', 'pi', 'gemini', 'cursor-agent', 'aider', 'crush', 'goose',
               'kiro-cli', 'qwen', 'copilot'}


# ---------------------------------------------------------------- agterm

def ctl(*args, env=None, timeout=5):
    """Run one `agtermctl session ...` command on this row. True when it worked; never raises."""
    env = os.environ if env is None else env
    binary = env.get('AGTERMCTL') or shutil.which('agtermctl') or APP_CTL
    argv = [binary, *args, '--target', env.get('AGTERM_SESSION_ID', '')]
    if args[1:2] in (('status',), ('progress',)) and env.get('AGTERM_PANE_ID'):
        argv += ['--pane-id', env['AGTERM_PANE_ID']]
    if env.get('AGTERM_SOCKET'):
        argv += ['--socket', env['AGTERM_SOCKET']]
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=timeout).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def status(args):
    return ctl('session', 'status', *args)


def owns_pane(table=None, pid=None):
    """False when a second agent sits above this hook's agent: a worker must not repaint its parent's row.

    An unreadable process table counts as owning the pane, as in agterm's own hook."""
    if table is None:
        try:
            table = subprocess.run(['ps', '-axo', 'pid=,ppid=,command='], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return True
    parents = {}
    for line in table.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            parents[int(parts[0])] = (int(parts[1]), parts[2])
    pid, found, previous = pid or os.getppid(), 0, None
    for _ in range(24):
        if pid not in parents:
            break
        parent, command = parents[pid]
        words = command.split()
        name = words[0].rsplit('/', 1)[-1].lstrip('-').strip('()')
        if name in ('node', 'bun', 'deno') and len(words) > 1:
            name = words[1].rsplit('/', 1)[-1]
        if name in AGENT_NAMES:
            found += name != previous
            previous = name
        else:
            previous = None
        if name in ('login', 'agterm'):
            break
        pid = parent
    return found < 2


# ---------------------------------------------------------------- state per row

def row_path(terminal):
    return state_dir()/'rows'/(terminal + '.json')


def load_row(terminal):
    try:
        return json.loads(row_path(terminal).read_text()) if SAFE_ID.match(terminal or '') else {}
    except (OSError, ValueError):
        return {}


@contextmanager
def row(terminal):
    path = row_path(terminal)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (path.parent/'rows.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = load_row(terminal)
        before = json.dumps(data, sort_keys=True)
        yield data
        if json.dumps(data, sort_keys=True) != before:
            atomic_write(path, data)


# ---------------------------------------------------------------- the line under the row

def git_state(cwd):
    """{'branch', 'changed', 'ahead', 'behind', 'upstream'} or None outside Git."""
    try:
        out = subprocess.run(['git', '--no-optional-locks', '-C', str(cwd), 'status', '--porcelain=v2', '--branch'],
                             capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode:
        return None
    state = {'branch': '', 'changed': 0, 'ahead': 0, 'behind': 0, 'upstream': False}
    oid = ''
    for line in out.stdout.splitlines():
        if line.startswith('# branch.oid '):
            oid = line[13:][:7]
        elif line.startswith('# branch.head '):
            state['branch'] = line[14:]
        elif line.startswith('# branch.ab '):
            ahead, behind = line[12:].split()
            state.update(upstream=True, ahead=int(ahead), behind=-int(behind))
        elif line[:2] in ('1 ', '2 ', 'u ', '? '):
            state['changed'] += 1
    if state['branch'] == '(detached)':
        state.update(branch=oid + ' detached', upstream=True)
    return state


def plain(text, limit):
    text = ' '.join(''.join(c if c.isprintable() else ' ' for c in str(text)).split())
    return text if len(text) <= limit else text[:limit-1] + '…'


def escape(text):
    return re.sub(r'([\\`*_\[\]{}()<>#+!|~^&-])', r'\\\1', text)


def line_text(git, step):
    parts = []
    if git:
        parts.append('**%s**' % escape(plain(git['branch'], 40)))
        if git['changed']:
            parts.append('^[%d changed](color: "orange")' % git['changed'])
        if git['ahead']:
            parts.append('^[%d unpushed](color: "blue")' % git['ahead'])
        if git['behind']:
            parts.append('^[%d behind](color: "purple")' % git['behind'])
        if not git['upstream']:
            parts.append('^[local only](dim: true)')
    if step:
        parts.append('step %d/%d' % (step['at'], step['total']) + (' ' + escape(plain(step['text'], 40)) if step.get('text') else ''))
    return ' · '.join(parts)


def refresh_line(terminal, cwd=None):
    """Rewrite the line under the row from Git and the saved step."""
    data = load_row(terminal)
    text = line_text(git_state(cwd or data.get('cwd') or os.getcwd()), data.get('step'))
    return ctl('session', 'info', text, '--markdown') if text else ctl('session', 'info', '--clear')


def steps_of(payload):
    """The step a Plannotator Inbox checklist is on, from a Post Tool Use payload; None when it has none."""
    args = payload.get('tool_input')
    if not isinstance(args, dict) or 'plannotator' not in str(payload.get('tool_name')):
        return None
    steps = [s for s in args.get('steps') or [] if isinstance(s, dict) and s.get('status') != 'dropped']
    if not steps:
        return None
    at = next((i for i, s in enumerate(steps) if s.get('status') == 'doing'), None)
    if at is None:
        at = next((i for i, s in enumerate(steps) if s.get('status') != 'done'), None)
    if at is None:
        return {}  # everything is done: drop the step
    return {'at': at+1, 'total': len(steps), 'text': str(steps[at].get('step') or '')}


def step_command(argv):
    """`agents agent step`: set or clear the plan step shown under this session's row."""
    import argparse
    p = argparse.ArgumentParser(prog='agents agent step', description=step_command.__doc__)
    p.add_argument('step', nargs='?', help='current step and total, for example 3/7')
    p.add_argument('text', nargs='*', help='a few words about the step')
    p.add_argument('--clear', action='store_true', help='remove the step')
    a = p.parse_args(argv)
    match = re.match(r'^(\d+)/(\d+)$', a.step or '')
    if not a.clear and not (match and 1 <= int(match.group(1)) <= int(match.group(2))):
        raise ValueError('step needs CURRENT/TOTAL, for example 3/7, or --clear')
    terminal = os.environ.get('AGTERM_SESSION_ID')
    if not terminal:
        print('Not in agterm; nothing to show.')
        return 0
    with row(terminal) as data:
        data.pop('step', None)
        if match and not a.clear:
            data['step'] = {'at': int(match.group(1)), 'total': int(match.group(2)), 'text': ' '.join(a.text)}
    if not refresh_line(terminal):
        raise ValueError('agterm did not accept the line')
    return 0


# ---------------------------------------------------------------- the Inbox question

ASKS = re.compile(r'^\s*:::(question|action)', re.M)


def waiting(sessions, threads=(), base=None):
    """Threads where a question from one of these agent sessions still waits for the person."""
    from ..plannotator import inbox
    base = Path(base or os.environ.get('PLANNOTATOR_DATA_DIR') or Path.home()/'.plannotator')
    sessions, threads, found = set(filter(None, sessions)), set(threads), []
    for project in inbox.projects(base):
        grouped = {}
        for message in inbox._records(Path(project['dir'])/'messages.jsonl').values():
            grouped.setdefault(message.get('thread_id'), []).append(message)
        for thread, messages in grouped.items():
            root = next((m for m in messages if m.get('id') == thread), {})
            if root.get('resolved_at'):
                continue
            replaced = {str(ref).split('/')[0] for m in messages for ref in m.get('supersedes') or []}
            messages.sort(key=lambda m: m.get('created_at') or '')
            asked = False
            for message in messages:
                author = message.get('author') or {}
                if author.get('kind') == 'person':
                    asked = False
                elif (author.get('session') in sessions or thread in threads) and message.get('id') not in replaced \
                        and ASKS.search(message.get('body') or ''):
                    asked = True
            if asked:
                found.append(thread)
    return found


# ---------------------------------------------------------------- hooks

# Commands that run until stopped: they do not mean the agent is still working.
LONG_LIVED = re.compile(r'\b(npm|pnpm|yarn|bun)\s+(run\s+)?(dev|start|serve|preview)\b|\bvite\b(?!\s+build)|\bnext\s+dev\b|http\.server|'
                        r'\brunserver\b|\buvicorn\b|\bgunicorn\b|\bflask\s+run\b|\brails\s+s|\btail\b[^|;&]*\s-\w*[fF]|--watch\b|\bserve\b')


# Tests and builds, matched at the start of each part of a shell command line.
CHECK = re.compile(r"""(?:\S*/)?(?:
    (?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:test|build|check|lint|typecheck)[\w:.-]*
  | g?make(?!\s+(?:\S+\s+)*(?:clean|dev|help|install|run|serve|start|watch)\b)
  | (?:just|task|rake|turbo|nx)\s+(?:run\s+)?(?:test|build|check|lint)[\w:.-]*
  | cargo\s+(?:test|build|check|clippy|nextest|bench) | go\s+(?:test|build|vet) | (?:swift|dotnet|bazel)\s+(?:test|build)
  | gradlew? | mvnw? | xcodebuild | ninja | cmake\s+--build | ctest | tox | nox | pytest | jest | vitest | mocha | rspec | phpunit | tsc
  | playwright\s+test | cypress\s+run | (?:next|vite)\s+build | webpack | docker\s+(?:compose\s+|buildx\s+)?build
  | python[\d.]*\s+-m\s+(?:pytest|unittest|tox|build)
)(?=\s|$)""", re.X)
PREFIX = re.compile(r'(?:\w+=\S*\s+|(?:time|env|command|nice|npx|bunx|exec)\s+|(?:uv|poetry|pipenv|hatch)\s+run\s+|bundle\s+exec\s+)+')
QUOTED = re.compile(r"""<<-?\s*(['"]?)(\w+)\1.*?^\s*\2\s*$|'[^']*'|"(?:\\.|[^"\\])*\"""", re.S | re.M)


def runs_check(payload):
    """True when a tool call runs tests or a build and the agent waits for it."""
    args = payload.get('tool_input')
    command = args.get('command') if isinstance(args, dict) else None
    if isinstance(command, list):  # an argv; a shell's last word is the command line
        command = str(command[-1]) if '-c' in command or '-lc' in command else ' '.join(map(str, command))
    # Codex sends the text of a patch as a command too.
    if not isinstance(command, str) or args.get('run_in_background') or payload.get('tool_name') == 'apply_patch':
        return False
    for part in re.split(r'&&|\|\||[;|&\n(){}]', QUOTED.sub('_', command[:20000])):
        part = part.strip()
        part = part[len(prefix.group()):] if (prefix := PREFIX.match(part)) else part
        if CHECK.match(part) and not LONG_LIVED.search(part) and not re.search(r'\s(--help|--version)\b', part):
            return True
    return False


def turn_end(payload, base=None):
    """The status a finished Claude turn deserves."""
    if waiting([payload.get('session_id')], base=base):
        return BELL
    tasks = [t for t in payload.get('background_tasks') or [] if isinstance(t, dict) and t.get('status') in ('running', 'pending')]
    kinds = {t.get('type') for t in tasks if not LONG_LIVED.search(str(t.get('command') or ''))}
    if kinds & {'subagent', 'workflow', 'teammate'}:
        return WORKING
    if kinds & {'shell', 'monitor', 'MCP task'}:
        return RUNNING
    return DONE


def main_codex_thread(payload):
    """False for Codex's own helper threads, which run the same hooks as the conversation you see."""
    try:
        with open(payload['transcript_path'], encoding='utf-8') as stream:
            meta = json.loads(stream.readline()).get('payload', {})
        return isinstance(meta.get('source'), str) and meta.get('id') == payload.get('session_id')
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


CODEX_SCRIPT = '.config/agterm/agent-status/agterm-codex-status.sh'
CODEX_ACTIONS = {'start': 'session-start', 'prompt': 'user-prompt-submit', 'run': 'pre-tool-use', 'tool': 'post-tool-use', 'stop': 'stop'}


def codex_status(event, text):
    """Pass the event to agterm's Codex script; plain statuses when agterm has not installed it."""
    script = Path(os.environ.get('AGTERM_CODEX_STATUS') or Path.home()/CODEX_SCRIPT)
    if script.exists():
        subprocess.run([str(script), CODEX_ACTIONS[event]], input=text, text=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=8)
    else:
        status({'start': ['idle'], 'stop': DONE}.get(event, WORKING))


def hook(agent, event, text):
    terminal = os.environ.get('AGTERM_SESSION_ID')
    if not terminal or not SAFE_ID.match(terminal):
        return
    try:
        payload = json.loads(text or '{}')
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    check = event in ('run', 'failed') and runs_check(payload)
    if agent == 'claude' and event in ('run', 'failed') and not check:
        return  # runs before every command: leave as early as possible
    if not owns_pane():
        return
    if agent == 'codex' and event in CODEX_ACTIONS:
        codex_status(event, text)
    if agent == 'codex' and not main_codex_thread(payload):
        return
    if event in ('run', 'failed'):
        if check:
            status(RUNNING if event == 'run' else WORKING)
        return
    conversation = payload.get('session_id')
    if event == 'stop':
        if agent == 'claude':
            icon = turn_end(payload)
            status(icon)
            with row(terminal) as data:  # for checking why a row shows what it shows
                data['turn_end'] = {'status': icon, 'background': [[t.get('type'), t.get('status')] for t in payload.get('background_tasks') or []
                                                                   if isinstance(t, dict)]}
        elif waiting([conversation]):
            status(BELL)
    # A split pane's agent shares the row; the line describes the main pane.
    if os.environ.get('AGTERM_PANE', 'left') != 'left':
        return
    if event == 'end':
        ctl('session', 'info', '--clear')
        return
    step = steps_of(payload) if event == 'tool' else None
    with row(terminal) as data:
        if conversation and data.get('conversation') != conversation:
            data.pop('step', None)
        data.update(agent=agent, conversation=conversation or data.get('conversation'), cwd=payload.get('cwd') or data.get('cwd'))
        if step is not None:
            data.pop('step', None)
            if step:
                data['step'] = step
    refresh_line(terminal, payload.get('cwd'))


def main(argv):
    if len(argv) == 4 and argv[1] == 'hook':
        hook(argv[2], argv[3], sys.stdin.read())


if __name__ == '__main__':
    try:
        main(sys.argv)
    except BaseException:
        pass
    sys.exit(0)
