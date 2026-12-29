# Status, progress and hotkeys in agterm

What the sidebar says about each agent, and keys that act on the selected session. Turn it on with:

```sh
agents admin config run optional agterm-rows --yes
```

Then restart agent sessions. In Codex, run `/hooks` once and trust the new hooks. Kiro needs its own
hooks (`optional kiro-hooks`). Commands and options: [reference](../reference/agterm.md#rows-hotkeys-and-companions).

## Icons

| Icon | Meaning |
|---|---|
| Pulsing, default color | The agent works, or its subagents still do |
| Blue square | Tests or a build run, or background work goes on after the agent's turn |
| Violet bell | A question from this session waits in the Plannotator Inbox |
| Red triangle | The command you ran failed |
| Finished star | The turn or the command ended |

The bell stays until you answer in the Inbox. Ctrl+Option+Down, agterm's "next attention" key, stops at it.
Programs that run until stopped, such as `npm run dev` or `tail -f`, do not keep a row active. If you stop
background work by hand after the turn, the square stays until the next prompt.

## The line under the row

`main · 3 changed · 2 unpushed · step 3/7 write tests`. It changes when the agent edits files, runs a
command or ends its turn. The step comes from the Inbox checklist or from `agents agent step 3/7 write tests`.

## Tests and builds

When Claude or Codex runs a common test or build command (`npm test`, `make`, `pytest`, `cargo build` and
similar), its row shows the blue square until the command ends. For a progress bar, or for your own commands:

```sh
agents agterm run -- make test
agents agterm run --log -- make test    # and follow the output in a row below
```

## Hotkeys

| Key | What it does |
|---|---|
| Cmd+Shift+I | Go to the session's newest open Inbox thread, and back. Without a thread it opens the Inbox home page |
| Ctrl+Shift+E | Show only sessions active in the last 30 minutes, and all again |

Change a chord in `~/.config/agterm/keymap.conf`, outside the marked block: applying the setup again rewrites the block.

## Rows under a session

```sh
agents agterm companion log server.log
agents agterm companion url http://localhost:3000
agents agterm companion plan docs/plan.md
```

They open quietly and close with their session. To have agents open logs and dev servers and keep the plan step
current without being asked, add the shared rule:

```sh
agents admin instructions compose --add agterm-rows        # preview
agents admin instructions compose --add agterm-rows --yes
```
