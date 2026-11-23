from dataclasses import replace
from pathlib import Path

from minigalaxy.compat.model import CompatError, CompatRuntime

DEFAULT_UMU_BINARY = "umu-run"
DEFAULT_GAME_ID = "0"

GE_PROTON = CompatRuntime(key="GE-Proton", name="GE-Proton (latest)", path="GE-Proton")
WINE_GE = CompatRuntime(key="Wine-GE", name="Wine-GE (latest)", path="Wine-GE", no_proton=True)
CUSTOM = CompatRuntime(key="custom", name="Custom path", path="")

BUILTIN_PATHS = frozenset({GE_PROTON.path, WINE_GE.path})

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
