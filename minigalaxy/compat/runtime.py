import os
from dataclasses import dataclass, replace
from pathlib import Path

from minigalaxy.compat.model import CompatError, CompatRuntime

DEFAULT_UMU_BINARY = "umu-run"
DEFAULT_GAME_ID = "0"

GE_PROTON = CompatRuntime(key="GE-Proton", name="GE-Proton (latest)", path="GE-Proton")
WINE_GE = CompatRuntime(key="Wine-GE", name="Wine-GE (latest)", path="Wine-GE", no_proton=True)
CUSTOM = CompatRuntime(key="custom", name="Custom path", path="")

BUILTIN_PATHS = frozenset({GE_PROTON.path, WINE_GE.path})

# Directories that hold installed Proton/Wine builds on a typical Linux host.
_DISCOVERY_DIRS = (
    ("~/.local/share/Steam/compatibilitytools.d", "compatibilitytools.d"),
    ("~/.local/share/umu/compatibilitytools", "compatibilitytools"),
)
# A build is only usable if umu can load it from one of these markers.
_RUNTIME_MARKERS = ("toolmanifest.vdf", "proton")


_RUNTIME_ALIASES = {
    "ge-proton": GE_PROTON.key,
    "geproton": GE_PROTON.key,
    "wine-ge": WINE_GE.key,
    "winege": WINE_GE.key,
}


def available_runtimes() -> list[CompatRuntime]:
    return [GE_PROTON, WINE_GE, CUSTOM]


def config_text(config, key: str) -> str:
    value = getattr(config, key, "")
    return value.strip() if isinstance(value, str) else ""


def resolve_runtime(config) -> CompatRuntime:
    selected = config_text(config, "compat_runtime") or GE_PROTON.key
    configured_path = config_text(config, "compat_runtime_path")
    key = _RUNTIME_ALIASES.get(selected.lower(), selected)

    if key in (GE_PROTON.key, WINE_GE.key):
        runtime = GE_PROTON if key == GE_PROTON.key else WINE_GE
        if not configured_path:
            return runtime
        path = str(Path(configured_path).expanduser())
        return replace(
            runtime,
            name=Path(path).name or runtime.name,
            path=path,
            no_proton=runtime.no_proton or _is_wine_ge_path(path),
        )

    if key == CUSTOM.key:
        if not configured_path:
            raise CompatError("No compatibility runtime path is configured for the custom runtime.")
        path = str(Path(configured_path).expanduser())
        return CompatRuntime(
            key=CUSTOM.key,
            name=Path(path).name or CUSTOM.name,
            path=path,
            no_proton=_is_wine_ge_path(path),
        )

    raise CompatError(f"Unknown compatibility runtime: {selected}")


def _is_wine_ge_path(path: str) -> bool:
    lowered = path.lower()
    return "wine-ge" in lowered or "winege" in lowered


@dataclass(frozen=True)
class RuntimeSelection:
    """A runtime choice read from somewhere other than the global config."""

    compat_runtime: str = ""
    compat_runtime_path: str = ""


def _per_game_selection(game) -> RuntimeSelection:
    reader = getattr(game, "runtime_override", None)
    if not callable(reader):
        return RuntimeSelection()
    try:
        key, path = reader()
    except (OSError, ValueError) as error:
        raise CompatError(f"Could not read the runtime override for the game: {error}") from error
    return RuntimeSelection(key or "", path or "")


def resolve_runtime_for(config, game=None) -> CompatRuntime:
    """Resolve the runtime to use, honouring a per-game override.

    An override replaces the whole selection: it never inherits the global
    compat_runtime_path, because picking a token like "GE-Proton" for one game must not
    silently resolve to whatever custom build happens to be configured globally.
    """
    if game is None:
        return resolve_runtime(config)

    selection = _per_game_selection(game)
    if not selection.compat_runtime and not selection.compat_runtime_path:
        return resolve_runtime(config)

    key = selection.compat_runtime or (CUSTOM.key if selection.compat_runtime_path else GE_PROTON.key)
    return resolve_runtime(RuntimeSelection(key, selection.compat_runtime_path))


def discover_installed_runtimes() -> list[CompatRuntime]:
    """List Proton/Wine builds already installed on this host.

    Discovered builds reuse the "custom" key so that resolving them keeps working
    unchanged; the UI only needs name and path.
    """
    found: dict[str, CompatRuntime] = {}
    for directory, _label in _candidate_dirs():
        try:
            entries = sorted(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir():
                continue
            if not any((entry / marker).exists() for marker in _RUNTIME_MARKERS):
                continue
            key = str(entry.resolve())
            if key in found:
                continue
            found[key] = CompatRuntime(
                key=CUSTOM.key,
                name=entry.name,
                path=str(entry),
                no_proton=_is_wine_ge_path(str(entry)),
            )
    return sorted(found.values(), key=lambda runtime: runtime.name.lower())


def _candidate_dirs():
    directories = []
    compat_root = os.environ.get("STEAM_COMPAT_CLIENT_INSTALL_PATH", "")
    if compat_root:
        directories.append((Path(compat_root) / "compatibilitytools.d", "STEAM_COMPAT"))
    for pattern, label in _DISCOVERY_DIRS:
        directories.append((Path(pattern).expanduser(), label))
    return directories


def runtime_choices() -> list[CompatRuntime]:
    """Every selectable runtime: the tokens first, then installed builds."""
    return [*available_runtimes(), *discover_installed_runtimes()]
