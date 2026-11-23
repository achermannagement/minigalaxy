---
feature: modernization/foundation
status: delivered
updated: 2026-11-23
source: feature/modernize
---

# Foundation: Python, Dependencies, Tooling, Packaging

## Report

**What was built** — `pyproject.toml` is the single source of truth for Python >=3.15, current PyGObject/requests/Textual dependencies and a dev group; `uv.lock` is committed and mirrored into pinned requirements files. flake8 7.x is configured for all built-in checks (E, W, F, C90) with zero findings and no blanket ignores. All three GitHub Actions workflows were removed, a local `scripts/check.sh` was added, and version 2.0.0 metadata, Debian control and AppImage recipe were refreshed for GTK4/libadwaita/WebKitGTK 6 and Python 3.15.

**Verification** — `uv lock --check` PASS; `uv build` PASS (2.0.0 wheel + sdist); `flake8 .` PASS; `python -m minigalaxy --version` PASS. Full suite: 199 tests OK after integration.

## [S1] Problem
The project declared four different Python floors (README 3.10, pyproject 3.11, CI 3.11, AppImage 3.12), three different PyGObject floors, unpinned `requests`, no lockfile, a soft lint config, obsolete GitHub Actions workflows, and inconsistent version metadata (1.4.2 in most places, 1.4.3 in CHANGELOG).

## [S2] Design

### S2.1 Python and dependencies
- `pyproject.toml` becomes the single source of truth: `requires-python = ">=3.15"`, classifier `Programming Language :: Python :: 3.15`, license GPL-3.0-only.
- Runtime dependencies: `PyGObject>=3.58`, `requests>=2.34,<3`, `textual>=7,<8` (exact current stable resolved by `uv lock`). WebKitGTK 6 is a system GI typelib, not a pip package; document `gir1.2-webkit-6.0`, GTK4 and libadwaita as system requirements.
- Dev/test dependencies in a `[dependency-groups] dev` group: `flake8` (latest), `coverage`, `simplejson` only if still needed by tests. Remove `requirements.txt` and `requirements-testing.txt` as sources of truth; if the AppImage recipe needs a requirements file, generate it as a pinned mirror and keep it aligned with `uv.lock`.
- Commit `uv.lock`. Local commands: `uv sync`, `uv run python -m unittest discover -v tests`, `uv run flake8 .`.

### S2.2 Lint
- Delete `.flake8.soft`.
- `.flake8`: `select = E,W,F,C90`, `max-line-length = 127`, `max-complexity = 10`, keep directory excludes. This enables every built-in flake8 check; no plugin rules.
- Fix all findings. Narrow `# noqa` is permitted only where Python/GI import order makes an import unavoidable (for example `gi.require_version` before `from gi.repository import …`), and must name the exact code. No blanket per-file ignores.
- Add a local `scripts/check.sh` (lint + tests) since GitHub Actions workflows are removed.

### S2.3 Workflows and release metadata
- Delete `.github/workflows/pythontests.yml`, `changelogtest.yml`, `release.yml`. Keep `.github/pull_request_template.md`.
- Set version to `2.0.0` in `minigalaxy/version.py`, `CHANGELOG.md`, `data/io.github.sharkwouter.Minigalaxy.metainfo.xml`, `debian/changelog`, and README where applicable.
- Refresh `debian/control` (debhelper compat, `python3-all`, GTK4/libadwaita/WebKitGTK6 typelibs, Python 3.15, Standards-Version) and `appimage-recipe/` + `scripts/make-appimage.sh` for Python 3.15 and the new system libraries.
- `setup.py` keeps translation compilation but is adapted to the new version source and package data layout; translation `.po`/`.pot` files are retained even though strings change.

### S2.4 Verification
- `uv sync` succeeds and `uv.lock` is stable.
- `uv run flake8 .` exits 0 with all built-in rules selected.
- `uv run python -m unittest discover -v tests` passes after the rest of the modernization lands; during this task the existing suite must still pass.
- `python -m build` (or `uv build`) produces wheel/sdist.

## [S3] Out of Scope
- New CI system or GitHub Actions replacement.
- Third-party flake8 plugins, Ruff, mypy/pyright.
- Changing the changelog's historical entries beyond adding the 2.0.0 release note.

## Tasks
- [x] T1.1: Rewrite pyproject dependency/version metadata, add uv.lock, remove redundant requirements files — acceptance: `uv sync` works on Python 3.15
- [x] T1.2: Enable all built-in flake8 rules and fix every finding — acceptance: `uv run flake8 .` exits 0
- [x] T1.3: Remove GitHub Actions workflows; add local check script — acceptance: no workflow files remain, `scripts/check.sh` runs lint + tests
- [x] T1.4: Bump version metadata and refresh Debian/AppImage packaging — acceptance: 2.0.0 everywhere, build succeeds

## Journey log
None
