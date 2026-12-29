# Changelog

All notable changes to this project are listed here, newest first. Each release's section is
used as the notes of its GitHub release (`scripts/release.py`).

## [Unreleased]

## [0.1.13] - 2026-12-29

### Added
- agterm rows (`agents admin config run optional agterm-rows --yes`): a line with branch, changed files,
  unpushed commits and plan step; a violet bell while a question waits in the Plannotator Inbox; a Claude
  row stays active while background work runs; a blue square while Claude or Codex runs tests or a build;
  Codex rows report working, waiting and finished.
- Hotkeys: Cmd+Shift+I goes to the session's Inbox thread and back, Ctrl+Shift+E shows recent sessions.
- `agents agterm run -- COMMAND` shows a test run or build on the row; `agents agterm companion` opens a
  log, a dev server or a plan under a session; `agents agent step` sets the plan step.
- Shared rule `agterm-rows` (off by default): agents open logs and dev servers under their session and keep the
  plan step current without being asked.

### Changed
- New agterm rows no longer show the record id under the name; `agents agterm session list` has it.

## [0.1.12] - 2026-12-21

### Fixed
- Resumed Kiro sessions in agterm now refresh their pane registration so the
  Inbox relay can deliver replies even when the session start hook was missed.
  A delayed end event from an old pane no longer removes the new registration.

## [0.1.11] - 2026-12-17

### Fixed
- Projects → `sync-windows` removes empty workspaces for disabled projects. It keeps
  workspaces with sessions and leaves startup and ordinary bootstrap unchanged.

### Added
- `agents admin inbox adopt` (and the `inbox-adopt` job) opens the launch's Inbox thread as a
  companion page of the new agterm row when the `inbox-agterm-companion` rule is installed. A
  session started from the Inbox runs outside agterm, so its agent could reply there but never
  opened the page.

## [0.1.10] - 2026-12-15

### Fixed
- A typed `agents` in a pane still printed nothing and opened a new shell when that pane's shell or
  agent had been started by the automatic first-prompt menu, for example after a resumed Codex
  updated itself and exited. The menu's internal handoff marker leaked into everything it started;
  `agents agterm startup` now drops it. Panes opened before this fix heal when they restart.

## [0.1.9] - 2026-12-06

### Removed
- `agents admin inbox rename`, `subject` and `reopen`. Plannotator 0.29.21 does these itself on the
  running Inbox: `rename_thread` (`name`, `subject`) and `resolve_message` with `resolved: false`.
  The `plannotator-state` skill and the docs now point there. `author`, `withdraw` and `move` stay.

## [0.1.8] - 2026-12-04

### Added
- **Search sessions…** in the startup provider menu, above Plain shell: one filterable list of
  earlier Claude, Codex, Kiro, Antigravity and OpenCode sessions. The first row switches the scope
  from this project (default) to all projects. Choosing a session resumes it in its own folder and,
  inside agterm, first moves the pane into that project's workspace (same window only).

## [0.1.7] - 2026-11-30

### Changed
- Snippet `inbox-agterm-companion` is stricter: every Inbox write (`send_message`, `submit_guide`,
  `card`) inside agterm is followed by opening its companion page, and a missing page counts as a
  failure. `inbox-policy` adds the same check to its end-of-turn checklist.

### Added
- Kiro hook `inbox-companion` (in `scripts/configure-kiro.py`): after an Inbox write inside agterm it
  prints a reminder to open the companion page. Run `scripts/configure-kiro.py --apply` to add it.

## [0.1.6] - 2026-11-29

### Fixed
- A typed `agents` in a pane that still had a restart pin printed nothing and just opened a new shell,
  for example after a resume failed and left a plain shell. Only the automatic first-prompt hook skips
  the menu for a pinned pane now; a typed `agents` always shows the project and agent menu.

## [0.1.5] - 2026-11-27

### Added
- `agents admin inbox adopt --auto` and the `inbox-adopt` launchd job (`agents admin config run optional
  inbox-adopt --yes`): sessions Plannotator starts from the Inbox, for example from a phone, get an agterm
  row without a manual `adopt`. The job runs on a timer rather than as a loop, adopts each launch once and
  does nothing without agterm. Settings `inbox.auto_adopt` (on) and `inbox.adopt_interval_minutes` (5),
  also in `agents configure`; `remove-inbox-adopt` removes the job.

### Changed
- The Inbox rule snippet says that a session started from the Inbox answers in that thread by default.

## [0.1.4] - 2026-11-27

### Added
- `agents admin project edit --add-root PATH` and `--remove-root PATH` change a single root;
  `--root` still replaces the whole list (now stated in the docs). A project keeps at least one root.
- `agents admin project push-order` reorders the agterm sidebar to the configured project order,
  `pull-order` copies the sidebar order back into the config, and `project order --send` pushes
  after a change. Workspaces that are not configured projects keep their slots.
- `agents configure` Projects section: add, remove or replace root folders, move a project up or
  down, and apply or read the order of a window's projects to or from agterm.

## [0.1.3] - 2026-11-26

### Added
- `agents zellij run --resurrect` brings back an exited session and starts its tabs again;
  `--fresh` kills and deletes the session (live or exited) and starts a new one. The exited-session
  error names both commands.
- `agents configure` Projects section: `sync-windows` runs `agents agterm bootstrap` to create
  missing agterm windows and workspaces for enabled projects.

### Changed
- The hotkey cheatsheet action moved from the Projects section to agterm settings.

## [0.1.2] - 2026-11-26

### Added
- Snippet `inbox-agterm-companion` (on by default): inside agterm, an agent shows each Inbox
  thread it waits on as a companion page of its own session.
- Snippet `inbox-links` (off by default): agents always give the Inbox thread link, preferring
  a stable address that your local instructions name.

## [0.1.1] - 2026-11-26

### Added
- Push notifications are skipped while you are at the computer (macOS). A push goes out only
  when the last keyboard or mouse input is at least `notify.away_after_seconds` old (default
  120, 0 always sends) or the screen is locked (`notify.away_when_locked`, default on).
  Change both with `agents configure`, `agents admin config set` or
  `agents admin notify away-after|away-when-locked`. `agents admin notify test` ignores the check,
  and an idle time or lock state that cannot be read never suppresses a push.
- `scripts/release.py` uses the version's `CHANGELOG.md` section as the GitHub release notes and
  links the full comparison with the previous release; it refuses a release without such a section.

## [0.1.0] - 2026-11-25

### Added
- Initial public release: agterm launch and resume menus, projects and placement, session
  naming, shared agent instructions, skills store, read-only agent consults, push notifications
  through ntfy, Inbox integration, optional Textual configurator, installer and Homebrew tap.
