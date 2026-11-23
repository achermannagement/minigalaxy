""" MiniGalaxy packages """
from enum import Enum


class Platform(str, Enum):
    """
    Legacy platform enum retained while other modules are migrated.

    WINDOWS is the only supported target: all installs and launches go through UMU.
    LINUX remains only so migrated metadata and older callers can still be read.
    """
    LINUX = "linux"
    WINDOWS = "windows"
