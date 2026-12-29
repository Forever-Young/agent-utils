---
id: agterm-rows
title: Logs, dev servers and plan steps in agterm
summary: Inside agterm, open long logs and dev servers as rows under your session and keep the plan step current
applies-to: all
default: off
conflicts:
---
# Rule: logs, dev servers and plan steps in agterm

Inside agterm (the `AGTERM_SESSION_ID` variable is set), show the owner what runs, without being
asked. Outside agterm, or if `agents` is not installed, skip this silently.

- **Log.** When you start work that writes to a file and takes longer than about a minute, run
  `agents agterm companion log FILE` once.
- **Dev server.** When you start one that the owner may want to look at, run
  `agents agterm companion url ADDRESS` once it answers. Skip servers that only your own checks use.
- **Plan step.** When you work through a plan of three or more steps without an Inbox checklist, run
  `agents agent step 3/7 write tests` as each step starts, and `agents agent step --clear` after
  the last one. An Inbox checklist shows its step by itself.

Do not add `--show`: rows open quietly and the owner switches when ready. Open one row per file or
address. Run tests and builds as usual, without a wrapper.
