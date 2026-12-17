"""Explicit configuration Sync. Ordinary bootstrap only creates workspaces."""
from ... import cli


def cleanup(ag, window, wid, tree):
    for project in window.get('projects', []):
        if project.get('enabled') is not False:
            continue
        name = project['name']
        label = f"{window['name']} / {name}"
        rows = [r for r in tree.get('workspaces', []) if r.get('name') == name]
        if not rows:
            continue
        target = rows[0].get('id')
        if len(rows) != 1 or not target or target in ('root', 'active'):
            print(f'Kept {label}: ambiguous workspace')
            continue
        if rows[0].get('sessions') != []:
            print(f'Kept {label}: sessions present or unknown')
            continue
        # A session may have appeared since bootstrap read the window.
        fresh = ag.call('tree', '--window', wid, json_result=True) or {}
        matches = [r for r in fresh.get('tree', fresh).get('workspaces', [])
                   if r.get('name') == name]
        if len(matches) != 1 or matches[0].get('id') != target or matches[0].get('sessions') != []:
            print(f'Kept {label}: workspace changed')
            continue
        ag.call('workspace', 'delete', '--target', target, '--window', wid)
        print(f'Removed empty workspace {label}')


def main():
    return cli.main(['bootstrap'], sync_cleanup=cleanup)


if __name__ == '__main__':
    raise SystemExit(main())
