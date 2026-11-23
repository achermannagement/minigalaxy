"""Screens used by the Textual frontend."""

from minigalaxy.tui.screens.dialogs import ConfirmScreen, ErrorScreen, LoginScreen
from minigalaxy.tui.screens.library import LibraryScreen
from minigalaxy.tui.screens.preferences import PreferencesScreen

__all__ = [
    "ConfirmScreen", "ErrorScreen", "LibraryScreen", "LoginScreen", "PreferencesScreen",
]
