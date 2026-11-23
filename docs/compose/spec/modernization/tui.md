---
feature: modernization/tui
status: delivered
updated: 2026-11-23
source: feature/modernize
---

# Textual TUI Frontend

## Report

**What was built** — `minigalaxy/tui/` provides `TuiFrontend`, a Textual app implementing the `Frontend` protocol. It renders core snapshots, subscribes to all core events via `call_from_thread`, supports login, library list, download/install/update/launch/cancel/uninstall, logout, compatibility runtime preferences, and modal error/confirmation/login screens. No TUI module imports core services or GI.

**Verification** — 8 TUI tests PASS (startup snapshot, event-driven updates, command dispatch, login flows, modals, runtime config); full suite 199 tests OK; `--ui tui --version` and `--help` PASS; lint clean. Interactive terminal use was not manually exercised; the Textual async harness covered the UI paths.

## [S1] Problem
There was no non-GUI way to use Minigalaxy. Servers, SSH sessions and terminal-only desktops could not run the GTK client, and the old architecture would have required duplicating game lifecycle logic in a second frontend.

## [S2] Design

### S2.1 Scope
A working TUI covering core flows: login (open system browser plus paste the auth code, or paste code directly), library list with install/update/launch actions, download/install progress, logout, and compatibility runtime selection. DLC management and advanced filters remain GTK-only.

### S2.2 Implementation
- `minigalaxy/tui/` package with `app.py` (Textual `App` implementing `Frontend`), `screens/library.py`, `screens/preferences.py`, `widgets/game_list.py`, `widgets/progress.py`.
- Textual is a runtime dependency; it is imported only by the TUI package and selected by `--ui tui` (or `auto` with no display).
- Events from the core `EventBus` are delivered through `App.call_from_thread()`; user actions call application commands directly. No direct API/filesystem/installer imports.
- Login through `Frontend.request_login()`: print the URL, optionally launch the default browser via a safe system opener, then prompt for the code. No embedded browser or WebKit dependency in the TUI.
- Errors and confirmations use Textual modal screens; notifications use a status bar / log pane.
- Keyboard-driven, no mouse requirement; respects terminal capabilities and degrades gracefully in small terminals.

### S2.3 Verification
- Tests with a fake core (or the real core with fake API/download manager) cover: startup renders library snapshot, event updates list/progress, install/launch commands dispatched, login returns code, runtime selection writes config.
- `python -m minigalaxy --ui tui --version` and `--help` work without GI installed.
- Manual interactive smoke test in a terminal if possible; otherwise document the limitation.

## [S3] Out of Scope
- Full GTK feature parity (DLC, categories, search filters, artwork, properties dialog).
- Mouse-first UI or image rendering.
- Bundling Textual into the GTK frontend's dependency path.

## Tasks
- [x] T6.1: TUI app shell, frontend protocol implementation, event bridging — acceptance: app renders snapshot and events without GI
- [x] T6.2: Library list, install/update/launch actions, progress display — acceptance: core commands dispatch from TUI and progress events render
- [x] T6.3: Login, preferences (compat runtime), errors/confirmations — acceptance: full core-flow TUI usable end to end with fake backend tests

## Journey log
None
