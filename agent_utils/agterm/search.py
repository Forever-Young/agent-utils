"""Global session search for the startup menu: all agents, optionally all projects."""
from pathlib import Path
import subprocess

SEARCH_AGENTS=('claude','codex','kiro-cli','agy','opencode')
LIMIT=200
TOGGLE='toggle'


def _root(path):
    return str(Path(path).expanduser().resolve())


def _owner(pairs,cwd):
    """The (window, project) whose deepest root contains cwd, or None."""
    best=None
    for w,p in pairs:
        for root in p['roots']:
            root=_root(root)
            if cwd==root or cwd.startswith(root.rstrip('/')+'/'):
                if best is None or len(root)>best[0]:best=(len(root),w,p)
    return best[1:] if best else None


def collect(data,current,all_projects,agents,limit=LIMIT):
    """Return (rows, errors). A row is {agent,id,title,window,project,cwd}."""
    from ..cli import projects
    from .history import claude_history,codex_history,kiro_history,agy_history,opencode_session_entries
    pairs=projects(data) if all_projects else [current]
    roots=sorted({_root(r) for _,p in pairs for r in p['roots']})
    rows=[];errors=[]
    for agent in agents:
        try:
            if agent=='opencode':
                for w,p in pairs:
                    if len(p['roots'])!=1:continue
                    try:found=opencode_session_entries(p)
                    except (OSError,ValueError,subprocess.SubprocessError):continue
                    rows+=[{'agent':agent,'id':ident,'title':label.rsplit(' · ',1)[0],
                            'window':w,'project':p,'cwd':_root(p['roots'][0])} for label,ident in found]
                continue
            if agent=='agy':
                # No folder in Antigravity's list: offer them in every scope, resume in this project.
                rows+=[{'agent':agent,'id':r['conversation_id'],'title':r['title'],'window':current[0],
                        'project':current[1],'cwd':_root(current[1]['roots'][0]),'global':True}
                       for r in agy_history(limit)]
                continue
            found={'claude':claude_history,'codex':codex_history,'kiro-cli':kiro_history}[agent](roots,limit)
            for row in found:
                owner=_owner(pairs,_root(row['cwd']))
                if owner is None:continue
                rows.append({'agent':agent,'id':row['conversation_id'],'title':row['title'],
                             'window':owner[0],'project':owner[1],'cwd':_root(row['cwd'])})
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            errors.append(agent+': '+str(exc))
    return rows,errors


def entries(rows,all_projects):
    from ..cli import AGENT_NAMES
    result=[]
    for row in rows:
        label=AGENT_NAMES.get(row['agent'],row['agent'])+' · '+row['title']
        if row['title'].startswith(('Claude ','Codex ','Kiro ','Antigravity ')):label+=' · '+row['id'][:8]
        if row.get('global'):label+=' · any project'
        elif all_projects:label+=' · '+row['project']['name']
        result.append((label,row))
    return result


def search_sessions(data,window,project,pick=None,back=True):
    """Menu over every session; the first row switches between this project and all.

    Returns (window, project, agent, session id), BACK or None."""
    from ..cli import AGENT_NAMES,BACK,pick as default_pick
    from .startup import visible_agents
    pick=pick or default_pick
    agents=[a for a in visible_agents(data) if a in SEARCH_AGENTS]
    all_projects=False;cache={}
    while True:
        if all_projects not in cache:cache[all_projects]=collect(data,(window,project),all_projects,agents)
        rows,errors=cache[all_projects]
        for message in errors:print('Session search: '+message)
        scope='all projects' if all_projects else project['name']
        switch=('Search scope: '+scope+' · select to switch to '+('this project' if all_projects else 'all projects'),TOGGLE)
        title='Search sessions ('+', '.join(AGENT_NAMES.get(a,a) for a in agents)+')'
        choice=pick(title,[switch]+entries(rows,all_projects),back=back)
        if choice is TOGGLE:all_projects=not all_projects;continue
        if choice is None or choice is BACK:return choice
        # Resume in the session's own folder first; other roots follow.
        from .startup import SINGLE_ROOT_AGENTS
        roots=[choice['cwd']]+([] if choice['agent'] in SINGLE_ROOT_AGENTS else
                               [r for r in choice['project']['roots'] if _root(r)!=choice['cwd']])
        return choice['window'],{**choice['project'],'roots':roots},choice['agent'],choice['id']


def move_to_workspace(ag,tree,session_id,window_id,window_name,target_window,project):
    """Move this pane into the project's workspace (same window only). Returns a note or None."""
    tree=tree.get('tree',tree)
    if not session_id or not window_id:return None
    if window_name and target_window['name']!=window_name:
        return 'Session is in window '+target_window['name']+'; agterm cannot move a session across windows, so it stays here.'
    workspace=next((w for w in tree.get('workspaces',[]) if w.get('name')==project['name']),None)
    if workspace is None:return 'No workspace named '+project['name']+'; the session stays here.'
    if any(row.get('id')==session_id for row in workspace.get('sessions',[])):return None
    try:ag.call('session','move',workspace['id'],'--target',session_id,'--window',window_id)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        return 'Moving to workspace '+project['name']+' failed: '+str(exc)
    return None
