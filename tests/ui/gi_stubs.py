"""Minimal GTK/WebKit stubs for deterministic UI tests without a display."""

from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import sys


def stub_widget(name=""):
    widget = MagicMock(name=name)
    widget.get_first_child.return_value = None
    widget.get_selected.return_value = 0
    widget.get_text.return_value = ""
    widget.get_active.return_value = False
    widget.get_uri.return_value = ""
    return widget


class StubBuilder:
    def __init__(self):
        self.objects = {}

    def add_from_file(self, path):
        self.path = path

    def get_object(self, name):
        if name not in self.objects:
            self.objects[name] = stub_widget(name)
        return self.objects[name]


def _repository():
    repository = ModuleType("gi.repository")
    repository.Gtk = SimpleNamespace(
        Builder=StubBuilder,
        CssProvider=MagicMock(),
        StringList=MagicMock(),
        StyleContext=MagicMock(),
        Window=MagicMock(),
        STYLE_PROVIDER_PRIORITY_APPLICATION=1,
    )
    repository.Adw = SimpleNamespace(
        Application=MagicMock(),
        ApplicationWindow=MagicMock(),
        AlertDialog=MagicMock(),
        PreferencesDialog=MagicMock(),
        Toast=MagicMock(),
        init=MagicMock(),
    )
    repository.Gio = SimpleNamespace(
        ApplicationFlags=SimpleNamespace(DEFAULT_FLAGS=0),
        AppInfo=MagicMock(),
        Notification=MagicMock(),
    )
    repository.Gdk = SimpleNamespace(Display=MagicMock())
    repository.Gdk.Display.get_default.return_value = None
    repository.GLib = SimpleNamespace(
        idle_add=lambda callback, *args: callback(*args) or 1,
        timeout_add=lambda _interval, callback, *args: callback(*args) or 1,
        source_remove=lambda _identifier: None,
        MainLoop=MagicMock(),
    )
    repository.WebKit = SimpleNamespace(WebView=MagicMock())
    repository.WebKit.WebView.new.return_value = stub_widget("web_view")
    return repository


def start_gi_stubs():
    """Install stubs until the returned patcher is stopped."""
    gi = ModuleType("gi")
    gi.require_version = MagicMock()
    repository = _repository()
    patcher = patch.dict(sys.modules, {"gi": gi, "gi.repository": repository})
    patcher.start()
    for name in tuple(sys.modules):
        if name.startswith("minigalaxy.ui") or name == "minigalaxy.css":
            del sys.modules[name]
    return repository, patcher
