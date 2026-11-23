"""GTK 4/libadwaita bindings and template loading helpers."""

from contextlib import contextmanager
from importlib.resources import as_file
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402,F401

from minigalaxy.resources import get_ui_data_file  # noqa: E402


@contextmanager
def ui_file(name: str):
    """Expose a packaged UI template as a real path for Gtk.Builder."""
    with as_file(get_ui_data_file(name)) as path:
        yield Path(path)


def load_ui(name: str) -> str:
    with ui_file(name) as path:
        return path.read_text(encoding="utf-8")


def load_builder(name: str) -> Gtk.Builder:
    with ui_file(name) as path:
        builder = Gtk.Builder()
        builder.add_from_file(str(path))
    return builder
