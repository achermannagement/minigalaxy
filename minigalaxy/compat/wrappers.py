"""Park bundled graphics-wrapper DLLs that do not work under Wine.

dgVoodoo ships replacement DirectDraw/D3D DLLs next to a game's executable and does not
work under Wine (upstream declares Wine unsupported and auto-closes reports about it).
Wine's own DirectDraw does work for the games affected by this, but only once dgVoodoo's
DLLs are actually gone: ``WINEDLLOVERRIDES`` is not equivalent, because forcing Wine's
builtins for the whole D3D stack leaves the game rendering nothing.

The DLLs are therefore moved into a dot-directory inside the install directory rather
than deleted, so the change stays visible and reversible.
"""

import logging
from pathlib import Path

LOGGER = logging.getLogger(__name__)

# Names dgVoodoo uses for its wrappers. Checked case-insensitively against the
# directory entries, because shipped installs use names like "D3DImm.dll".
WRAPPER_DLL_NAMES = ("ddraw.dll", "d3d8.dll", "d3d9.dll", "d3dimm.dll")

PARK_DIR_NAME = ".minigalaxy-bypassed"

# dgVoodoo stamps its name into the UTF-16 version resource, which is what tells its
# DLLs apart from the Microsoft redistributables that share the same file names.
_MARKER = "dgVoodoo".encode("utf-16-le")


def park_dir(directory) -> Path:
    return Path(directory) / PARK_DIR_NAME


def is_dgvoodoo_dll(path) -> bool:
    """Whether this file is a dgVoodoo wrapper, by its embedded version resource."""
    try:
        return _MARKER in Path(path).read_bytes()
    except OSError as error:
        LOGGER.warning("Could not read %s: %s", path, error)
        return False


def find_dgvoodoo_dlls(directory) -> list[Path]:
    """dgVoodoo wrappers sitting next to a game's executable."""
    try:
        entries = sorted(Path(directory).iterdir())
    except OSError:
        return []
    found = []
    for entry in entries:
        if entry.name.lower() not in WRAPPER_DLL_NAMES:
            continue
        if not entry.is_file():
            continue
        if is_dgvoodoo_dll(entry):
            found.append(entry)
    return found


def apply_bypass(directory, enabled: bool):
    """Reconcile the install directory with the requested bypass state.

    Idempotent, and safe to call on every launch: with the bypass off it only puts back
    wrappers that are missing, and with it on it only moves wrappers that are present.

    Returns (moved, restored) file names so the caller can report what changed.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return [], []
    if not enabled:
        return [], _restore(park_dir(directory), directory)
    return _park(directory, find_dgvoodoo_dlls(directory)), []


def _park(directory: Path, wrappers) -> list[str]:
    if not wrappers:
        return []
    parked = park_dir(directory)
    try:
        parked.mkdir(exist_ok=True)
    except OSError as error:
        LOGGER.warning("Could not create %s: %s", parked, error)
        return []
    moved = []
    for wrapper in wrappers:
        try:
            wrapper.replace(parked / wrapper.name)
        except OSError as error:
            LOGGER.warning("Could not move %s aside: %s", wrapper, error)
            continue
        LOGGER.info("Bypassed %s (moved to %s)", wrapper.name, parked)
        moved.append(wrapper.name)
    return moved


def _restore(parked: Path, directory: Path) -> list[str]:
    if not parked.is_dir():
        return []
    try:
        entries = sorted(parked.iterdir())
    except OSError:
        return []
    restored = []
    for entry in entries:
        live = directory / entry.name
        if live.exists():
            # Something reinstalled a wrapper; keep the game's own copy and leave the
            # parked one alone rather than deleting either.
            LOGGER.warning("Not restoring %s: %s already exists", entry.name, live)
            continue
        try:
            entry.replace(live)
        except OSError as error:
            LOGGER.warning("Could not restore %s: %s", live, error)
            continue
        LOGGER.info("Restored %s", live)
        restored.append(entry.name)
    return restored
