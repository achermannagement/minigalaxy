---
feature: modernization/compatibility
status: delivered
updated: 2026-11-23
source: feature/modernize
---

# UMU Compatibility Layer and Windows-Only Games

## Report

**What was built** — `minigalaxy/compat/` centralizes runtime resolution and UMU command/environment construction for GE-Proton, Wine-GE and custom paths, with per-game overrides and clear errors for missing tools. Installer and launcher paths now run exclusively through `umu-run`; Linux extraction and DOSBox/ScummVM/start.sh paths were removed, the API selects only Windows installers, Linux-only games are hidden, and migrated native installs are flagged unsupported. Desktop entries are written to the XDG applications directory.

**Verification** — 58 focused compatibility tests PASS (command/env for all runtime modes, per-game overrides, prefix recreation, Windows-only selection, no direct Wine calls); full suite 199 tests OK; lint clean.

## [S1] Problem
Wine support was hard-coded: `get_wine_path()` looked up `wine`, prefixes lived at `<game install>/prefix`, installers were run with `wine <installer>`, launch commands were prefixed with `env WINEPREFIX=... wine`, and WINE-specific registry/config/winetricks helpers were scattered through `launcher.py`, `installer/core.py` and `ui/properties.py`. There was no Proton or UMU support and no way to switch runtimes without editing code. Linux-game support doubled the install/launch code paths.

## [S2] Design

### S2.1 Compatibility service
- New `minigalaxy/compat/` package: `runtime.py` (runtime catalog + resolution), `umu.py` (UMU command/env builder), `service.py` (CompatibilityService used by core), `model.py` (`CompatRuntime`, `CompatContext`).
- All install and launch commands are built by one `UmuRunner.build(context, executable, args)` helper:
  - Command: `umu-run <executable> <args...>` (or `umu-run` wrapper configured by `compat.umu_binary`).
  - Environment: `GAMEID` (default `0`, per-game override), `STORE=gog`, `WINEPREFIX` under XDG data `prefixes/<game-id>`, `PROTONPATH` resolved from the selected runtime, `UMU_NO_PROTON=1` for Wine-GE runtimes, `UMU_RUNTIME_UPDATE=0` by default.
  - Prefix contains the existing `dosdevices/c:/game` symlink to the install directory, recreated before install/launch.
- Runtime selection is data, not code: built-in catalog entries for `GE-Proton` (latest), `Wine-GE` (latest), plus `custom` with an arbitrary path/name. Config keys `compat_runtime`, `compat_runtime_path`, `compat_game_id`. Changing a version = changing one setting (or the path); no source edits.

### S2.2 Install and launch flow
- GOG API selection always requests Windows installers; `__platform_from_product`, `Platform.LINUX` branches, `start.sh`, DOSBox and ScummVM paths are removed.
- Library sync hides games with no Windows installer. Installed games flagged `compat: unsupported` by migration are shown as unsupported and never launched.
- Install: Inno Setup two-stage silent/wizard flow retained but invoked via `umu-run`; `innoextract --list-languages` retained for language detection; synthetic `unins000.exe` marker retained.
- Launch: `goggame-<id>.info` primary `playTask` → `umu-run …`; fallbacks to `.lnk`/`.exe` also through `umu-run`; existing GameMode/MangoHUD and user env injection retained in a UI-agnostic `LaunchCommand`.
- `.desktop` files use the UMU command, `PrefersNonDefaultGPU`/Wayland-compatible fields where relevant, and live in `$XDG_DATA_HOME/applications`.
- Compatibility tools (winecfg/regedit/winetricks) are exposed through the service where UMU supports them; unsupported tools are hidden rather than calling `wine` directly. The WINE registry `.reg` resource is retained and applied through the runtime when creating a prefix.

### S2.3 Frontend surface
- Preferences exposes a runtime dropdown (GE-Proton / Wine-GE / custom path), optional per-game override in properties, and a "no UMU found" warning. No direct WINE path fields.
- Error reporting distinguishes missing `umu-run`, missing runtime, and installer/launcher failure, with actionable messages.

### S2.4 Verification
- Unit tests assert exact command/env construction for GE-Proton, Wine-GE and custom runtimes; per-game overrides; prefix symlink creation; Windows-only installer selection; hiding Linux-only games; unsupported installed games never launch.
- Tests use fake runners/filesystems; no Wine or Proton installation required.

## [S3] Out of Scope
- Bundling WINE/Proton/UMU binaries; they remain external system dependencies.
- Automatic conversion or reinstall of existing native-Linux installs.
- Non-GOG sources or non-Windows game formats.

## Tasks
- [x] T4.1: Compatibility runtime catalog, UMU command builder, config resolution — acceptance: command/env tests pass for all runtime modes
- [x] T4.2: Convert installer and launcher to UMU; remove Linux paths — acceptance: install/launch tests pass, no direct `wine` calls remain
- [x] T4.3: Windows-only library policy + unsupported flags — acceptance: Linux-only games hidden, migrated native installs flagged and inert
- [x] T4.4: Preferences/properties runtime controls — acceptance: frontend exposes runtime switching without code edits

## Journey log
None
