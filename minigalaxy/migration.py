import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from minigalaxy import xdg
from minigalaxy.config import Config

MARKER_NAME = "migration.json"
TRANSIENT_KEYS = frozenset({"current_downloads", "paused_downloads", "schema_version"})
ARTWORK_DIRS = ("thumbnails", "covers", "icons")
LEGACY_PREFIX_NAME = "prefix"


@dataclass
class MigrationReport:
    copied: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    dry_run: bool = False

    def render(self) -> str:
        heading = "Migration dry run" if self.dry_run else "Migration"
        lines = [heading, f"Copied: {len(self.copied)}", f"Skipped: {len(self.skipped)}",
                 f"Failed: {len(self.failed)}", f"Removed: {len(self.removed)}"]
        for title, items in (("Copied", self.copied), ("Skipped", self.skipped),
                             ("Failed", self.failed), ("Removed", self.removed),
                             ("Warnings", self.warnings)):
            lines.extend(f"  {title}: {item}" for item in items)
        return "\n".join(lines)


@dataclass(frozen=True)
class _TargetPaths:
    config_file: Path
    state_dir: Path
    game_state_dir: Path
    categories_file: Path
    cache_dir: Path
    download_dir: Path
    marker: Path

    @classmethod
    def from_root(cls, root: Path | None) -> "_TargetPaths":
        if root is None:
            return cls.from_env(None)
        root = Path(root).expanduser()
        if root.name == xdg.APP_ID and root.parent.name == "config":
            root = root.parent.parent
        env = {
            "XDG_CONFIG_HOME": str(root / "config"),
            "XDG_DATA_HOME": str(root / "data"),
            "XDG_STATE_HOME": str(root / "state"),
            "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_RUNTIME_DIR": str(root / "runtime"),
        }
        return cls.from_env(env)

    @classmethod
    def from_env(cls, env) -> "_TargetPaths":
        state_dir = xdg.state_dir(env)
        return cls(
            config_file=xdg.config_dir(env) / "config.json",
            state_dir=state_dir,
            game_state_dir=xdg.game_state_dir(env),
            categories_file=xdg.categories_file(env),
            cache_dir=xdg.cache_dir(env),
            download_dir=xdg.download_dir(env),
            marker=state_dir / MARKER_NAME,
        )


def _default_legacy_root(env_name: str, fallback: str) -> Path:
    value = os.environ.get(env_name)
    base = Path(value) if value and os.path.isabs(value) else Path.home() / fallback
    return base / "minigalaxy"


def _legacy_config_root(legacy_root: Path | None) -> Path:
    if legacy_root is not None:
        return Path(legacy_root).expanduser()
    return _default_legacy_root("XDG_CONFIG_HOME", ".config")


def _legacy_cache_root(legacy_root: Path, report: MigrationReport) -> Path:
    candidates = []
    if legacy_root.name == "minigalaxy" and legacy_root.parent.name == "config":
        candidates.append(legacy_root.parent.parent / "cache" / "minigalaxy")
    if legacy_root == _default_legacy_root("XDG_CONFIG_HOME", ".config"):
        candidates.append(_default_legacy_root("XDG_CACHE_HOME", ".cache"))
    candidates.extend([legacy_root.parent / "cache" / "minigalaxy", legacy_root / "cache", legacy_root])
    for candidate in candidates:
        if (candidate / "categories.json").is_file():
            return candidate
        if any((candidate / name).is_dir() for name in (*ARTWORK_DIRS, "download")):
            return candidate
    report.warnings.append(f"No legacy cache data found under {legacy_root}")
    return candidates[0]


def _read_json(path: Path, report: MigrationReport | None) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.decoder.JSONDecodeError, UnicodeDecodeError, OSError) as error:
        if report is not None:
            report.failed.append(f"unreadable JSON {path}: {error}")
            report.warnings.append(f"Skipped unreadable file {path}")
        return {}
    if not isinstance(data, dict):
        if report is not None:
            report.failed.append(f"invalid JSON structure in {path}")
        return {}
    return data


def _is_dropped(key: str) -> bool:
    lowered = key.lower()
    return key in TRANSIENT_KEYS or lowered in {"platform_mode", "show_windows_games"} or "wine" in lowered


def _legacy_install_dir(config: dict) -> Path:
    value = config.get("install_dir")
    if not isinstance(value, str) or not value:
        return Path.home() / "GOG Games"
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path.home() / path


def _platforms_from_state(data: dict) -> list[str]:
    values = []
    for key in ("platform", "platforms", "target_platform"):
        value = data.get(key)
        if isinstance(value, str):
            values.append(value.lower())
        elif isinstance(value, (list, tuple)):
            values.extend(str(item).lower() for item in value)
    return values


def _is_native_linux(data: dict, install_dir: Path, legacy_config: dict) -> bool:
    if any("linux" in value for value in _platforms_from_state(data)):
        return True
    if install_dir.is_dir():
        markers = ("start.sh", "gog_com.sh", os.path.join("data", "noarch"))
        if any((install_dir / marker).exists() for marker in markers):
            return True
        mode = legacy_config.get("platform_mode")
        if isinstance(mode, str) and "linux" in mode.lower():
            windows_markers = (install_dir / "unins000.exe").is_file() or bool(
                list(install_dir.glob("goggame-*.info"))
            )
            if not windows_markers:
                return True
    return False


def _copy_file(source: Path, target: Path, label: str, report: MigrationReport, dry_run: bool) -> None:
    if not source.is_file():
        report.skipped.append(f"{label}: no source file {source}")
        return
    if target.exists():
        report.skipped.append(f"{label}: already present at {target}")
        return
    if dry_run:
        report.copied.append(f"{label}: {source} -> {target}")
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    except OSError as error:
        report.failed.append(f"{label}: {error}")
        report.warnings.append(f"Could not copy {label} from {source}")
        return
    report.copied.append(f"{label}: {source} -> {target}")


def _copy_tree(source: Path, target: Path, label: str, report: MigrationReport, dry_run: bool) -> None:
    """Copy the files of *source* that *target* does not have yet."""
    if not source.is_dir():
        report.skipped.append(f"{label}: no source directory {source}")
        return
    if source.resolve() == target.resolve():
        report.skipped.append(f"{label}: source and target are the same directory")
        return
    files = sorted(path for path in source.rglob("*") if path.is_file())
    missing = [path for path in files if not (target / path.relative_to(source)).exists()]
    if not missing:
        report.skipped.append(f"{label}: nothing new to copy into {target}")
        return
    if dry_run:
        report.copied.append(f"{label}: {len(missing)} file(s) -> {target}")
        return
    copied = 0
    for source_file in missing:
        target_file = target / source_file.relative_to(source)
        try:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, target_file)
        except OSError as error:
            report.failed.append(f"{label} {source_file.name}: {error}")
            continue
        copied += 1
    if copied:
        report.copied.append(f"{label}: {copied} file(s) -> {target}")
    if copied != len(missing):
        report.warnings.append(
            f"Could not copy {len(missing) - copied} of the {label} files from {source}"
        )


def _migrate_config(values: dict, target: _TargetPaths, install_root: Path,
                    report: MigrationReport, dry_run: bool) -> None:
    applicable = {key: value for key, value in values.items() if not _is_dropped(key)}
    if not applicable.get("install_dir"):
        applicable["install_dir"] = str(install_root)
    existing = _read_json(target.config_file, None)
    new_values = {key: value for key, value in applicable.items() if key not in existing}
    if not dry_run:
        config = Config(str(target.config_file))
        if new_values:
            config.update_values(new_values)
        else:
            config.save()
    if not new_values:
        report.skipped.append(f"config: no new settings to migrate ({target.config_file})")
        return
    report.copied.append(f"config: {len(new_values)} setting(s) -> {target.config_file}")
    for key in ("username", "refresh_token"):
        if key in new_values:
            report.copied.append(f"config {key}: migrated")


def _migrate_game_state(source_dir: Path, target: _TargetPaths, install_root: Path,
                        legacy_config: dict, report: MigrationReport, dry_run: bool) -> None:
    if not source_dir.is_dir():
        report.skipped.append(f"game state: no source directory {source_dir}")
        return
    for source in sorted(source_dir.glob("*.json")):
        target_file = target.game_state_dir / source.name
        if target_file.exists():
            report.skipped.append(f"game state {source.name}: already present at {target_file}")
            continue
        data = _read_json(source, report)
        if not data:
            continue
        state = {key: value for key, value in data.items() if not _is_dropped(key)}
        native = _is_native_linux(data, install_root / source.stem, legacy_config)
        if native:
            state["compat"] = "unsupported"
        if not dry_run:
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
        suffix = " (compat=unsupported)" if native else ""
        report.copied.append(f"game state {source.name} -> {target_file}{suffix}")


def _repair_install_dir(target: _TargetPaths, legacy_config_root: Path,
                        report: MigrationReport, dry_run: bool) -> None:
    """Restore a legacy install root when an earlier migration left it defaulted."""
    existing = _read_json(target.config_file, None)
    if existing.get("install_dir"):
        return
    legacy_config = _read_json(legacy_config_root / "config.json", report)
    install_root = _legacy_install_dir(legacy_config)
    if not install_root.is_dir():
        return
    if not dry_run:
        config = Config(str(target.config_file))
        config.install_dir = str(install_root)
        config.save()
    report.copied.append(f"install_dir repair: {install_root} -> {target.config_file}")


def _configured_install_dir(target: _TargetPaths) -> Path | None:
    value = _read_json(target.config_file, None).get("install_dir")
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path.home() / path


def _is_wine_prefix(path: Path) -> bool:
    """Whether a directory is a Wine prefix rather than game content."""
    if path.is_symlink() or not path.is_dir():
        return False
    return all((path / name).is_dir() for name in ("dosdevices", "drive_c"))


def _leads_back_to(link: Path, install_dir: Path) -> bool:
    """Whether following this link can land on the install directory again.

    That is the case when it points at the install directory itself or at one of its
    parents: a walker that follows it can descend back into the install directory and
    reach the prefix a second time.
    """
    try:
        target = link.resolve()
    except OSError:
        return False
    return target == install_dir or target in install_dir.parents


def _recursive_links(prefix: Path, install_dir: Path) -> list[Path]:
    """Symlinks inside a 1.x prefix that lead back to the install directory.

    Two kinds matter in practice: the ``C:\\game`` link 1.x pointed at the install
    directory, and the ``z:`` drive root, which reaches it through ``/``. Links that
    stay inside the prefix (``dosdevices/c:`` pointing at ``../drive_c``) are part of
    a working prefix and are left alone.
    """
    root = install_dir.resolve()
    links = []
    for current, dirnames, filenames in os.walk(prefix, followlinks=False):
        for name in (*dirnames, *filenames):
            path = Path(current) / name
            if path.is_symlink() and _leads_back_to(path, root):
                links.append(path)
    return sorted(links)


def _legacy_prefix_links(install_root: Path) -> list[tuple[Path, Path]]:
    """(install directory, link) for every 1.x prefix link that loops back to its game."""
    pairs = []
    for install_dir in sorted(path for path in install_root.iterdir() if path.is_dir()):
        prefix = install_dir / LEGACY_PREFIX_NAME
        if not _is_wine_prefix(prefix):
            continue
        pairs.extend((install_dir, link) for link in _recursive_links(prefix, install_dir))
    return pairs


def _remove_prefix_link(install_dir: Path, link: Path, report: MigrationReport,
                        dry_run: bool) -> None:
    label = f"legacy prefix link {link.relative_to(install_dir)}"
    if dry_run:
        report.removed.append(label)
        return
    try:
        link.unlink()
    except OSError as error:
        report.failed.append(f"{label}: {error}")
        report.warnings.append(f"Could not remove the recursive link {link}")
        return
    logging.info("Removed recursive legacy prefix link %s", link)
    report.removed.append(label)


def _clean_legacy_prefixes(install_root: Path | None, report: MigrationReport,
                           dry_run: bool) -> None:
    """Remove the links that make a 1.x prefix recurse into its install directory.

    minigalaxy 1.x used <install_dir>/prefix as WINEPREFIX and linked C:\\game to the
    install directory. The prefix lives inside that directory, so a walker that follows
    that link, or the z: drive root, lands on the install directory again and never
    terminates: Total Annihilation overran a heap buffer this way and exited with code
    5. Only the offending links go. The prefix itself can hold saves and is kept.
    """
    if install_root is None or not install_root.is_dir():
        report.skipped.append(f"legacy prefixes: no install directory {install_root}")
        return
    try:
        links = _legacy_prefix_links(install_root)
    except OSError as error:
        report.failed.append(f"legacy prefixes: {error}")
        report.warnings.append(f"Could not read the install directory {install_root}")
        return
    if not links:
        report.skipped.append(f"legacy prefixes: none recursive under {install_root}")
        return
    for install_dir, link in links:
        _remove_prefix_link(install_dir, link, report, dry_run)


def _prepare_target(target: _TargetPaths) -> None:
    for directory in (target.config_file.parent, target.game_state_dir, target.cache_dir, target.state_dir):
        directory.mkdir(parents=True, exist_ok=True)


def _write_marker(target: _TargetPaths, legacy_root: Path, cache_root: Path) -> None:
    target.marker.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "legacy_config_root": str(legacy_root),
        "legacy_cache_root": str(cache_root),
    }
    target.marker.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _migrate_artwork(cache_root: Path, target: _TargetPaths, report: MigrationReport,
                     dry_run: bool) -> None:
    for name in ARTWORK_DIRS:
        _copy_tree(cache_root / name, target.cache_dir / name, f"cached {name}", report, dry_run)


def migrate(legacy_root: Path | None = None, target_root: Path | None = None,
            dry_run: bool = False) -> MigrationReport:
    """Copy 1.x data into the new XDG layout and undo the damage 1.x left behind.

    Legacy files are left alone, with one exception: the links that make a 1.x prefix
    recurse into its own install directory are removed, because they break the games
    that walk their install directory.
    """
    report = MigrationReport(dry_run=dry_run)
    legacy_config_root = _legacy_config_root(legacy_root)
    target = _TargetPaths.from_root(target_root)
    cache_root = _legacy_cache_root(legacy_config_root, report)
    if target.marker.is_file():
        report.warnings.append(
            f"Already migrated (marker {target.marker}); repairing missing artwork and "
            "legacy prefix links only."
        )
        _repair_install_dir(target, legacy_config_root, report, dry_run)
        _clean_legacy_prefixes(_configured_install_dir(target), report, dry_run)
        _migrate_artwork(cache_root, target, report, dry_run)
        return report

    legacy_config = _read_json(legacy_config_root / "config.json", report)
    install_root = _legacy_install_dir(legacy_config)

    if not dry_run:
        _prepare_target(target)
    _migrate_config(legacy_config, target, install_root, report, dry_run)
    _migrate_game_state(legacy_config_root / "games", target, install_root, legacy_config, report, dry_run)
    _clean_legacy_prefixes(install_root, report, dry_run)
    _copy_file(cache_root / "categories.json", target.categories_file, "categories", report, dry_run)
    _migrate_artwork(cache_root, target, report, dry_run)
    download_source = next((cache_root / name for name in ("download", "downloads")
                            if (cache_root / name).is_dir()), cache_root / "download")
    _copy_tree(download_source, target.download_dir, "kept installers", report, dry_run)

    if not dry_run:
        _write_marker(target, legacy_config_root, cache_root)
        report.copied.append(f"migration marker: {target.marker}")
    logging.info("Migration finished: %d copied, %d skipped, %d failed, %d removed",
                 len(report.copied), len(report.skipped), len(report.failed), len(report.removed))
    return report
