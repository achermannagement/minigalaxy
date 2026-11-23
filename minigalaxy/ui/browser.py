"""WebKitGTK 6 login view. Returns an auth code; it never exchanges tokens."""

from gettext import gettext as _
from urllib.parse import parse_qs, urlsplit

import gi

gi.require_version("WebKit", "6.0")
from gi.repository import WebKit  # noqa: E402

from minigalaxy.ui.gtk import Adw, GLib, Gtk, load_builder  # noqa: E402

_CODE_KEYS = ("code", "authorization_code", "auth_code")


class LoginBrowser:
    def __init__(self, auth_url: str, redirect_url: str = "", parent=None):
        self.auth_url = auth_url
        self.redirect_url = redirect_url
        self.code = None
        self.parent = parent
        self._window = None
        self._loop = None
        self._popups = []

        builder = load_builder("browser.ui")
        self.widget = builder.get_object("browser_root")
        builder.get_object("url_entry").set_text(auth_url)
        builder.get_object("close_button").connect("clicked", self._on_close)
        self.web_view = WebKit.WebView.new()
        self.web_view.connect("notify::uri", self._on_uri_changed)
        self.web_view.connect("create", self._on_create)
        builder.get_object("web_view_box").append(self.web_view)

    @staticmethod
    def extract_code(url: str, redirect_url: str = "") -> str | None:
        """Read the auth code from a navigation to the configured redirect URL."""
        parts = urlsplit(url)
        if redirect_url:
            expected = urlsplit(redirect_url)
            if parts[:3] != expected[:3]:
                return None
        values = {}
        for query in (parts.query, parts.fragment):
            values.update(parse_qs(query))
        for key in _CODE_KEYS:
            if values.get(key):
                return values[key][0]
        return None

    def run(self) -> str | None:
        self._window = Adw.ApplicationWindow(title=_("Log in to GOG"))
        self._window.set_transient_for(self.parent)
        self._window.set_default_size(1000, 700)
        self._window.set_content(self.widget)
        self._window.connect("close-request", self._on_close_request)
        self._window.present()
        self.web_view.load_uri(self.auth_url)
        self._loop = GLib.MainLoop()
        self._loop.run()
        return self.code

    def _on_uri_changed(self, web_view, _pspec) -> None:
        code = self.extract_code(web_view.get_uri() or "", self.redirect_url)
        if code:
            self._finish(code)

    def _on_create(self, view, *_args) -> object:
        related = WebKit.WebView.new()
        popup = Gtk.Window(title=_("Login popup"), transient_for=self._window)
        popup.set_child(related)
        popup.connect("close-request", self._on_popup_close)
        self._popups.append(popup)
        popup.present()
        return related

    def _on_popup_close(self, popup):
        popup.destroy()
        self._popups = [item for item in self._popups if item is not popup]
        return True

    def _on_close(self, *_args) -> None:
        self._finish(None)

    def _on_close_request(self, *_args) -> bool:
        self._finish(None)
        return True

    def _finish(self, code: str | None) -> None:
        self.code = code
        for popup in list(self._popups):
            popup.destroy()
        self._popups = []
        if self._loop is not None and self._loop.is_running():
            self._loop.quit()
        if self._window is not None:
            self._window.destroy()
