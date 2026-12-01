"""Main window: renders StoreSnapshot values and forwards user actions."""

from gettext import gettext as _

from minigalaxy.core.library import matches_filters
from minigalaxy.core.presentation import AuthStatus
from minigalaxy.ui.download_list import DownloadRow
from minigalaxy.ui.gametile import GameTile
from minigalaxy.ui.gtk import Adw, GLib, load_builder


class MainWindow:
    def __init__(self, app, dispatch, actions):
        self._dispatch = dispatch
        self._actions = actions
        self._updating = False
        self._search_timer = None
        self.migration_report = ""

        builder = load_builder("window.ui")
        self.widget = builder.get_object("root")
        self.window = Adw.ApplicationWindow(application=app, title="Minigalaxy")
        self.window.set_default_size(1000, 700)
        self.window.set_content(self.widget)
        self.window.connect("close-request", self._on_close_request)

        self.window_title = builder.get_object("window_title")
        self.view_stack = builder.get_object("view_stack")
        self.status_page = builder.get_object("status_page")
        self.toast_overlay = builder.get_object("toast_overlay")
        self.library_grid = builder.get_object("library_grid")
        self.download_list = builder.get_object("download_list")
        self.search_entry = builder.get_object("search_entry")
        self.installed_toggle = builder.get_object("installed_toggle")
        self.login_button = builder.get_object("login_button")

        builder.get_object("refresh_button").connect("clicked", self._on_refresh)
        self.search_entry.connect("search-changed", self._on_search_changed)
        self.installed_toggle.connect("toggled", self._on_installed_toggled)
        self.login_button.connect("clicked", self._on_login)
        builder.get_object("preferences_button").connect("clicked", self._on_preferences)
        builder.get_object("about_button").connect("clicked", self._on_about)

    def present(self) -> None:
        self.window.present()

    def close(self) -> None:
        self._cancel_search_timer()
        self.window.close()

    def render(self, snapshot) -> None:
        self._updating = True
        subtitle = snapshot.auth.username or (_("Offline") if snapshot.offline else _("Your GOG library"))
        self.window_title.set_subtitle(subtitle)
        self.login_button.set_label(
            _("Log out") if snapshot.auth.status is AuthStatus.SIGNED_IN else _("Log in")
        )
        if self.search_entry.get_text() != snapshot.filters.search:
            self.search_entry.set_text(snapshot.filters.search)
        if self.installed_toggle.get_active() != snapshot.filters.installed_only:
            self.installed_toggle.set_active(snapshot.filters.installed_only)
        self._updating = False
        self._fill_games(snapshot)
        self._fill_downloads(snapshot)
        if not snapshot.games:
            self.status_page.set_description(_("No games found in your library."))
            self.view_stack.set_visible_child_name("status")
        elif snapshot.downloads:
            self.view_stack.set_visible_child_name("downloads")
        else:
            self.view_stack.set_visible_child_name("library")

    def set_loading(self, reason: str = "") -> None:
        self.status_page.set_title(_("Loading library"))
        self.status_page.set_description(reason or _("Fetching your games…"))
        self.view_stack.set_visible_child_name("status")

    def set_migration_report(self, message: str) -> None:
        self.migration_report = message

    def show_toast(self, message: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _fill_games(self, snapshot) -> None:
        self._clear(self.library_grid)
        for view in snapshot.games:
            if not matches_filters(view, snapshot.filters):
                continue
            tile = GameTile(view, self._dispatch)
            for download in snapshot.downloads:
                if download.game_id == view.game_id:
                    tile.set_download_id(download.download_id)
                    break
            self.library_grid.append(tile.widget)

    def _fill_downloads(self, snapshot) -> None:
        self._clear(self.download_list)
        for view in snapshot.downloads:
            self.download_list.append(DownloadRow(view, self._dispatch).widget)

    @staticmethod
    def _clear(container) -> None:
        child = container.get_first_child()
        while child is not None:
            sibling = child.get_next_sibling()
            container.remove(child)
            child = sibling

    def _on_refresh(self, *_args) -> None:
        self._dispatch("refresh")

    def _cancel_search_timer(self) -> None:
        if self._search_timer is not None:
            GLib.source_remove(self._search_timer)
            self._search_timer = None

    def _dispatch_search(self, text: str) -> bool:
        self._search_timer = None
        self._dispatch("filters", search=text)
        return False

    def _on_search_changed(self, entry, *_args) -> None:
        if self._updating:
            return
        self._cancel_search_timer()
        self._search_timer = GLib.timeout_add(200, self._dispatch_search, entry.get_text())

    def _on_installed_toggled(self, button, *_args) -> None:
        if not self._updating:
            self._dispatch("filters", installed_only=button.get_active())

    def _on_login(self, *_args) -> None:
        self._actions["login"]()

    def _on_preferences(self, *_args) -> None:
        self._actions["preferences"]()

    def _on_about(self, *_args) -> None:
        self._actions["about"]()

    def _on_close_request(self, *_args) -> bool:
        self._actions["quit"]()
        return False
