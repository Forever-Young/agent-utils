---
id: inbox-agterm-companion
title: Open Inbox threads in agterm
summary: Inside agterm, every Inbox write is followed by opening its thread as a companion page of your own session
applies-to: all
default: on
conflicts:
---
# Rule: open Inbox threads in agterm

Inside agterm (`AGTERM_ENABLED=1`), every Inbox write is followed by one mandatory step: show
its thread as a companion page of your own session. This applies to every Inbox tool that
creates or updates a thread: `send_message`, `submit_guide` and `card`. Outside agterm, or
if `agtermctl` is missing, skip it silently; the chat link stays mandatory.

```
[ "$AGTERM_ENABLED" = 1 ] && agtermctl session overlay open --url "http://localhost:<port>/#thread=<thread id>" \
  --companion --js --navigation --target "$AGTERM_SESSION_ID" --socket "$AGTERM_SOCKET"
```

A missing companion page counts as a failure, the same as a missing `reply_to`. The only
test is `AGTERM_ENABLED=1`. Do not judge whether the page is worthwhile.

Checklist: before ending a turn that sent anything to the Inbox, confirm the Inbox message was
sent AND, in agterm, the companion page was opened.

- `<port>`: from the `URL:` line of `plannotator inbox status` (http://localhost:<port>/).
  The overlay runs on this Mac, so do not use a remote or proxy link here.
- `<thread id>`: the exact id of the thread (`msg_...`) from the tool result, never a name.
- Do not pass `--follow`: open it quietly, the owner switches when ready.
- One companion page per thread. If you already opened this thread in this session,
  do not open another; the open page updates itself.
- Never use a split pane or a session-wide overlay for this. Companion pages only.
- Close nothing yourself; the owner dismisses the page.
- A hook may print "open the companion page for this thread" after an Inbox write. Treat it
  as this rule, not as a suggestion.
