---
feature: modernization
status: delivered
updated: 2026-11-23
source: feature/modernize
---

# Minigalaxy Modernization

## Report

**What was built** — Minigalaxy 2.0.0 is now a Python 3.15 application with a headless core (`minigalaxy/core/`) that owns all state, events and commands, and two thin frontends: GTK4/libadwaita with WebKitGTK 6 login and a Textual TUI. All storage follows the reverse-DNS XDG layout, with non-destructive first-run and CLI migration from 1.x. Install and launch go exclusively through a UMU-backed compatibility layer with selectable GE-Proton/Wine-GE/custom runtimes; Linux-only games are hidden and migrated native installs are flagged unsupported. GitHub Actions workflows were removed, flake8 built-in checks are all enabled and clean, and Debian/AppImage metadata were refreshed.

**Verification** — `uv lock --check` PASS; `flake8 .` PASS (clean, all built-in rules); `unittest discover tests` PASS (199 tests); `uv build` PASS (2.0.0 wheel + sdist); CLI `--version`/`--help` PASS; GTK4 activate/quit smoke PASS under both `GDK_BACKEND=wayland` and `GDK_BACKEND=x11`; independent review PASS after two critical defects (duplicate login prompt, stale installer queue reference) were fixed and re-reviewed.

## [S1] Problem
Minigalaxy 1.4.2 was a GTK3/PyGObject desktop client tied to the X11-era GTK stack, hard-wired to the `wine` binary, split between Linux and Windows game support, and structured with nearly all application state and orchestration inside GTK widgets. It had no migration path from older layouts, no Wayland-first frontend, no second frontend, and no current CI/toolchain.

## [S2] Design

### S2.1 Sub-document map
| Sub-document | Scope |
|---|---|
| `modernization/foundation.md` | Python 3.15, dependencies, uv.lock, flake8, version 2.0.0, packaging, workflow removal |
| `modernization/xdg-migration.md` | Reverse-DNS XDG paths, config schema v2, automatic + CLI migration from 1.x |
| `modernization/core-architecture.md` | UI-agnostic core, event bus, frontend interface, command services, entry point |
| `modernization/compatibility.md` | UMU runtime abstraction, Proton/WINE/UMU compatibility, Windows-only game handling |
| `modernization/gtk4-frontend.md` | GTK4 + libadwaita frontend, WebKitGTK 6 login, Gio notifications |
| `modernization/tui.md` | Textual TUI frontend covering core flows |

### S2.2 Cross-cutting invariants
- Core packages never import `gi`, `Gtk`, `Adw`, `WebKit`, or any Textual module; `import minigalaxy.core` works on a headless machine.
- Frontends never own game lifecycle state; they render core events and dispatch core commands.
- All filesystem locations come from one XDG-aware path module; no hardcoded `~/.config`, `~/.cache`, `~/.local/share`, or `~/GOG Games`.
- Every game is a Windows game; all installs and launches go through the UMU compatibility service.
- Migration never deletes legacy data and is idempotent.
- `flake8` built-in checks (E, W, F, C90) all pass with no blanket exclusions.

### S2.3 Delivery order
Foundation → XDG/migration → core architecture → compatibility layer → frontends (GTK4 and TUI in parallel) → full verification and review.

## [S3] Out of Scope
- Native Linux game installs, DOSBox/ScummVM native launchers, `start.sh` launch paths.
- Full feature-parity TUI (DLC management, filters, preferences beyond compatibility runtime).
- Third-party flake8 plugins and Ruff.
- Automatic reinstall of legacy native-Linux games.
- Publishing, pushing, or opening a PR.

## Tasks
- [x] T1: Foundation tooling and packaging — acceptance: Python 3.15 + uv.lock, version 2.0.0, all built-in flake8 checks pass, no GitHub Actions workflows (covers: S2.2) (spec: `modernization/foundation.md`)
- [x] T2: XDG paths and 1.x migration — acceptance: new XDG layout in use, automatic + CLI migration tested with temp dirs (covers: S2.2) (spec: `modernization/xdg-migration.md`)
- [x] T3: Headless core and frontend boundary — acceptance: core imports without GI, event bus + services tested, both frontends consume one interface (covers: S2.2) (spec: `modernization/core-architecture.md`, depends: T2)
- [x] T4: UMU compatibility layer and Windows-only game policy — acceptance: runtime switch is a config change, Linux-only games hidden, old native installs flagged (covers: S2.2) (spec: `modernization/compatibility.md`, depends: T2)
- [x] T5: GTK4/libadwaita/WebKitGTK6 frontend — acceptance: app starts on Wayland and X11, login works, no logic in widgets (spec: `modernization/gtk4-frontend.md`, depends: T3, T4)
- [x] T6: Textual TUI frontend — acceptance: login/library/install/update/launch work from TUI using only core APIs (spec: `modernization/tui.md`, depends: T3, T4)
- [x] T7: Full verification, review, and spec finalization — acceptance: all tests + lint + build pass, reviewer findings resolved (depends: T1, T2, T3, T4, T5, T6)

## Journey log
Independent review caught two runtime defects that unit tests had missed: the GTK frontend and core both acted on `LoginRequired`, and shutdown read a stale package-level `INSTALL_QUEUE` re-export. Both got targeted regression tests. Transferable lesson: an event that is purely informational must be documented as such at the emission site, and mutable singletons should be read from their defining module.
