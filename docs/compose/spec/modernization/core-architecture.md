---
feature: modernization/core-architecture
status: delivered
updated: 2026-11-23
source: feature/modernize
---

# UI-Agnostic Core and Frontend Boundary

## Report

**What was built** — `minigalaxy/core/` owns immutable events, a thread-safe non-blocking event bus, replayable store snapshots, authentication/library/game services, view models and a `Frontend` protocol. All lifecycle logic was removed from GTK widgets. The entry point parses `--ui {auto,gtk,tui}`, migration flags and reset before lazily loading a frontend, uses an XDG runtime lock, and shuts down orderly (cancel queued work, wait for the active installer, notify the frontend). Core imports without GI. Two critical review findings — duplicate login prompting and a stale `INSTALL_QUEUE` reference — were fixed with regression tests.

**Verification** — 26 core tests and 37 game tests PASS; targeted login/shutdown regressions PASS; full suite 199 tests OK; headless import test PASS; lint clean.

## [S1] Problem
`ui/window.py`, `ui/library.py` and especially `ui/library_entry.py` (~977 lines) owned authentication, library sync, download/install/update state machines, configuration writes, file scanning, notifications and thread orchestration. `Game.library_tile` was a UI back-reference in the model. `GLib.idle_add` was the de facto thread-to-UI bus. This made a TUI impossible without duplicating business logic.

## [S2] Design

### S2.1 Package layout
- New `minigalaxy/core/` package: `application.py`, `events.py`, `library.py`, `games.py`, `auth.py`, `presentation.py` (view models), `state.py`.
- Existing `api.py`, `download_manager.py`, `installer/`, `launcher.py` became core internals; UI terminology (`__ui_queue`, "UI elements") was renamed to frontend-neutral names.
- `Game` lost `library_tile`; per-game UI state lives in core `GameState` records keyed by game id.
- Core imports no GI/GTK/Textual modules. A test asserts a clean headless import.

### S2.2 Event bus
- `EventBus` with `subscribe(event_type, handler) -> subscription`, `unsubscribe`, and `publish(event: Event)`. Thread-safe; `publish` never blocks on handlers longer than a handoff. Events are immutable dataclasses with a `game_id` where applicable: `LibraryLoading`, `LibraryUpdated`, `GameStateChanged`, `DownloadProgress`, `InstallProgress`, `LoginRequired`, `LoginCompleted`, `Error`, `MigrationFinished`.
- Frontends register handlers and marshal delivery to their own main loop (GTK via `GLib.idle_add` in the GTK package only; TUI via `call_from_thread`). Core never calls either.
- A replayable `ApplicationStore` snapshot (`games`, `downloads`, `filters`, `auth_state`) lets a new frontend render current state immediately after subscribing.

### S2.3 Commands / services
- `MinigalaxyApplication` owns `Config`, `Api`, `DownloadManager`, compatibility service and the event bus. It exposes async command methods: `start()`, `shutdown()`, `login(code)`, `logout()`, `refresh_library()`, `set_filters()`, `download_game(game_id)`, `cancel_download(id)`, `install/update/uninstall_game(game_id)`, `launch_game(game_id)`, `set_compat_runtime(name, path)`, `migrate(...)`.
- Library sync, local install detection, DLC/update checks and download preparation moved from `LibraryEntry` into `LibraryService` / `GameService`. Core handles its own threads and publishes events; no `time.sleep()` for UI pacing.
- A `Frontend` protocol defines `run()`, `close()`, `show_error(message)`, `ask_question(message) -> bool`, `request_login(auth_url, redirect_url) -> str | None`, `show_notification(message)`, `open_url(url)`. Both frontends implement it; core uses it only for user interaction requests.

### S2.4 Entry point and lifecycle
- `minigalaxy/minigalaxy.py` parses `--ui {auto,gtk,tui}`, `--migrate`, `--from PATH`, `--dry-run`, `--reset`, `--version` before importing any frontend.
- `auto` chooses GTK when `WAYLAND_DISPLAY` or `DISPLAY` is set, otherwise TUI. Explicit `--ui` overrides.
- Frontend modules are imported lazily by `--ui`; no top-level `gi` import in core or entry point.
- Single-instance handling uses `$XDG_RUNTIME_DIR` lock/socket from the XDG module; shutdown is idempotent: it stops accepting work, cancels queued downloads and installs, waits briefly for the active installer and notifies the frontend when an install continues in the background; SIGINT/SIGTERM handled.

### S2.5 Verification
- Tests: event bus subscribe/unsubscribe/threaded publish; store snapshot; service commands against fake API/download manager; migration event emission; `Frontend` protocol conformance checks for both frontends.
- `import minigalaxy.core` and `python -m minigalaxy --ui tui --version` work with no GI typelibs available (simulate by blocking `gi` import).

## [S3] Out of Scope
- Plugin system or third-party frontends beyond GTK and TUI.
- Changing GOG API endpoints or authentication protocol.
- Persisting UI-specific layout preferences in the core store (frontends own those via config keys).

## Tasks
- [x] T3.1: Event bus, store, immutable event models, headless import test — acceptance: core imports without GI and events are tested
- [x] T3.2: Application/controller and services migrated out of UI classes — acceptance: library, game lifecycle and auth flows work through commands with fake frontends
- [x] T3.3: Frontend protocol, lazy entry point, single-instance + shutdown — acceptance: both frontends can be selected via `--ui` and shut down cleanly

## Journey log
The core originally emitted `LoginRequired` and also called `Frontend.request_login()` directly; GTK handled the event by prompting a second time. `LoginRequired` is now informational only. Shutdown read `installer.INSTALL_QUEUE` from the package re-export, which stays `None` after `installer.core` rebinds the module global; it now reads the defining module directly. Both received regression tests.
