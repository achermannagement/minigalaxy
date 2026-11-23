---
feature: modernization/xdg-migration
status: delivered
updated: 2026-11-23
source: feature/modernize
---

# XDG Paths and 1.x Migration

## Report

**What was built** — A call-time `minigalaxy.xdg` module resolves all five XDG base directories under the reverse-DNS application id, including state, runtime and the XDG applications folder; `paths.py` re-exports legacy names for compatibility. Config schema v2 adds compatibility-runtime and UI keys, backs up corrupt files instead of deleting them, and no longer writes legacy platform flags. `migration.migrate()` copies tokens, config, game state, artwork, categories and kept installers from 1.x without altering source files, is idempotent and dry-run capable, and flags migrated native-Linux installs as unsupported. Both first-run auto-detection and `minigalaxy migrate [--from PATH] [--dry-run]` are wired.

**Verification** — 28 owned XDG/config/migration tests PASS; full suite 199 tests OK; lint clean.

## [S1] Problem
`paths.py:8-21` used only `XDG_CONFIG_HOME` and `XDG_CACHE_HOME`, hardcoding `~/.local/share/applications`, `~/GOG Games`, and `MINIGALAXY_DOWNLOAD_DIR`, and put state (current/paused downloads, per-game metadata, logs) in config/cache directories. There was no migration to a new layout and no config schema version. A new major version needed a clean, spec-compliant layout and a safe way to bring existing users' data across.

## [S2] Design

### S2.1 XDG layout
Application id: `io.github.sharkwouter.Minigalaxy`. A single path module resolves XDG base directories at call time (not import time) with the freedesktop fallbacks:
- Config: `$XDG_CONFIG_HOME/io.github.sharkwouter.Minigalaxy/config.json`
- Data: `$XDG_DATA_HOME/io.github.sharkwouter.Minigalaxy/` with `games/` (default install dir), `downloads/` (installers), `prefixes/` (compatibility prefixes)
- State: `$XDG_STATE_HOME/io.github.sharkwouter.Minigalaxy/` with `games/` (per-game JSON), `log/minigalaxy.log`, `library.json` (categories/filters cache)
- Cache: `$XDG_CACHE_HOME/io.github.sharkwouter.Minigalaxy/` with `thumbnails/`, `covers/`, `icons/`
- Runtime: `$XDG_RUNTIME_DIR/io.github.sharkwouter.Minigalaxy/` for the single-instance socket and locks
- Desktop entries: `$XDG_DATA_HOME/applications/`

Env override `MINIGALAXY_DOWNLOAD_DIR` is retained for compatibility but applied to the downloads path only. Locale resources continue to ship via package data. Paths are functions/dataclasses so tests can inject temporary roots without patching module globals.

### S2.2 Config schema v2
- `config.json` gains `"schema_version": 2`; unknown keys are preserved, not dropped.
- Remove platform-mode and Linux-game settings from the new schema. Add `compat_runtime`, `compat_runtime_path`, `compat_game_id`, `ui` and `max_parallel_*` settings.
- `Config` keeps atomic writes and batch editing; the old corrupt-file behaviour (silently deleting) is replaced by backing up the file before recovery.

### S2.3 Migration
`minigalaxy/migration.py` exposes `migrate(legacy_root: Path | None = None, target_root: Path | None = None, dry_run: bool = False) -> MigrationReport`:
- Legacy roots default to `~/.config/minigalaxy` and `~/.cache/minigalaxy`; legacy install dir comes from the old `install_dir` value (default `~/GOG Games`).
- Copies: config values that still apply; `refresh_token`/`username`; per-game JSON; categories; cached artwork; kept installer directories. Drops `platform_mode`, `show_windows_games`, WINE-specific overrides.
- Records imported native-Linux installs in the new state store with `compat: unsupported` so the library can flag them for reinstall; never points them at UMU.
- Never deletes, moves, or rewrites legacy files. Idempotent: a second run reports "already migrated" and changes nothing.
- `MigrationReport` lists copied/skipped/failed items and is logged and shown by both frontends.
- Trigger: automatic on first run when the new config is absent and a legacy config exists; explicit `minigalaxy migrate [--from PATH] [--dry-run]` CLI command for manual or repeat runs. `--reset` affects only new-layout data.

### S2.4 Verification
- Unit tests with `tempfile` roots cover: full migration, missing legacy data, corrupt legacy config, idempotency, custom `--from`, dry-run, and unsupported Linux-install marking.
- Tests assert source files remain byte-identical.
- Path tests assert every XDG env var is honoured, including unset and relative-value cases (relative XDG values are ignored per spec).

## [S3] Out of Scope
- Moving or converting game install directories.
- Migrating WINE prefixes into UMU prefixes (fresh prefixes are created on first launch).
- GUI migration wizard; migration result is shown as a normal notification/dialog.

## Tasks
- [x] T2.1: XDG path module and config schema v2 — acceptance: all paths resolve from XDG env vars, tests pass
- [x] T2.2: Migration module with report and idempotency — acceptance: temp-dir tests cover all cases, legacy files untouched
- [x] T2.3: Automatic first-run + CLI migrate command — acceptance: both entry points invoke the same function and surface the report

## Journey log
None
