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
        self._had_downloads = False
        self._tiles = {}
        self._download_rows = {}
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
        self._select_view(snapshot, bool(snapshot.downloads))

    def _select_view(self, snapshot, has_downloads: bool) -> None:
        """Switch pages only on transitions so the view switcher stays usable.

        Auto-switching is a convenience; it must never be the only way to change
        pages, or a stranded download row pins the user on the downloads page.
        """
        if not snapshot.games and not has_downloads:
            self.status_page.set_description(_("No games found in your library."))
            self.view_stack.set_visible_child_name("status")
            self._had_downloads = False
            return
        if has_downloads and not self._had_downloads:
            self.view_stack.set_visible_child_name("downloads")
        elif not has_downloads and self._had_downloads:
            self.view_stack.set_visible_child_name("library")
        elif self.view_stack.get_visible_child_name() == "status":
            # the loading page is not reachable from the switcher, so leave it
            self.view_stack.set_visible_child_name("downloads" if has_downloads else "library")
        self._had_downloads = has_downloads

    def set_loading(self, reason: str = "") -> None:
        self.status_page.set_title(_("Loading library"))
        self.status_page.set_description(reason or _("Fetching your games…"))
        self.view_stack.set_visible_child_name("status")

    def set_migration_report(self, message: str) -> None:
        self.migration_report = message

    def show_toast(self, message: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    def _fill_games(self, snapshot) -> None:
        """Reconcile the grid with the snapshot, touching only tiles that changed."""
        visible = [view for view in snapshot.games if matches_filters(view, snapshot.filters)]
        wanted = {view.game_id for view in visible}
        for game_id in [key for key in self._tiles if key not in wanted]:
            self.library_grid.remove(self._tiles.pop(game_id).widget)
        download_ids = {download.game_id: download.download_id for download in snapshot.downloads}
        for position, view in enumerate(visible):
            tile = self._tiles.get(view.game_id)
            if tile is None:
                tile = GameTile(view, self._dispatch)
                self._tiles[view.game_id] = tile
                self.library_grid.insert(tile.widget, position)
            elif tile.view != view:
                tile.render(view)
            tile.set_download_id(download_ids.get(view.game_id, ""))

    def _fill_downloads(self, snapshot) -> None:
        wanted = {view.download_id for view in snapshot.downloads}
        for download_id in [key for key in self._download_rows if key not in wanted]:
            self.download_list.remove(self._download_rows.pop(download_id).widget)
        for view in snapshot.downloads:
            row = self._download_rows.get(view.download_id)
            if row is None:
                row = DownloadRow(view, self._dispatch)
                self._download_rows[view.download_id] = row
                self.download_list.append(row.widget)
            elif row.view != view:
                row.render(view)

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
