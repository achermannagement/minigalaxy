"""Frontend behaviour tests with stubbed GI objects and no real display."""

import threading
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from tests.ui.gi_stubs import start_gi_stubs

_stub_repository, _stub_patcher = start_gi_stubs()

from minigalaxy.core.events import (  # noqa: E402
    DownloadProgress,
    Error,
    EventBus,
    GameStateChanged,
    InstallProgress,
    LibraryLoading,
    LibraryUpdated,
    LoginCompleted,
    LoginRequired,
    MigrationFinished,
)
from minigalaxy.core.frontend import Frontend  # noqa: E402
from minigalaxy.core.presentation import (  # noqa: E402
    AuthInfo, AuthStatus, Filters, GameView, StoreSnapshot,
)
from minigalaxy.core.state import State  # noqa: E402
from minigalaxy.ui import browser, download_list, frontend, gametile, game_options, preferences, window  # noqa: E402
from minigalaxy.ui.gtk import Gio  # noqa: E402


def tearDownModule():
    _stub_patcher.stop()


def make_application(snapshot=None):
    application = MagicMock()
    application.events = EventBus()
    application.snapshot.return_value = snapshot or StoreSnapshot()
    application.config = SimpleNamespace(compat_runtime="GE-Proton")
    application.compatibility = SimpleNamespace(
        available_runtimes=lambda: [
            SimpleNamespace(key="GE-Proton", name="GE-Proton (latest)")
        ],
        runtime_choices=lambda: [
            SimpleNamespace(key="GE-Proton", name="GE-Proton (latest)", path="GE-Proton")
        ],
    )
    return application


class FrontendTestCase(TestCase):
    def make_frontend(self, snapshot=None):
        application = make_application(snapshot)
        frontend_obj = frontend.GtkFrontend(application=application)
        self.addCleanup(application.events.close)
        self.addCleanup(frontend_obj.close)
        return application, frontend_obj

    def test_frontend_implements_protocol(self):
        _application, frontend_obj = self.make_frontend()
        self.assertIsInstance(frontend_obj, Frontend)

    def test_notification_uses_gio_application_api(self):
        _application, frontend_obj = self.make_frontend()

        class RegisteredApp:
            def __init__(self):
                self.notifications = []

            def get_is_registered(self):
                return True

            def send_notification(self, identifier, notification):
                self.notifications.append((identifier, notification))

            def quit(self):
                pass

        registered_app = RegisteredApp()
        frontend_obj.app = registered_app
        frontend_obj.show_notification("Migration finished")
        self.assertEqual(1, len(registered_app.notifications))
        self.assertIsNone(registered_app.notifications[0][0])

    def test_library_event_renders_snapshot(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.window = MagicMock()
        application.events.publish(LibraryUpdated((1,)))
        application.events.wait_for_idle()
        frontend_obj.window.render.assert_called_once_with(application.snapshot.return_value)

    def test_loading_event_uses_status_page(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.window = MagicMock()
        application.events.publish(LibraryLoading("refresh"))
        application.events.wait_for_idle()
        frontend_obj.window.set_loading.assert_called_once_with("refresh")
        frontend_obj.window.render.assert_not_called()

    def test_state_event_burst_renders_once(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.window = MagicMock()
        scheduled = []
        with patch("minigalaxy.ui.frontend.GLib") as glib:
            glib.idle_add.side_effect = lambda callback, *args: scheduled.append(callback)
            for _ in range(8):
                application.events.publish(LibraryUpdated((1,)))
                application.events.publish(GameStateChanged(1, State.DOWNLOADABLE))
                application.events.publish(DownloadProgress("save.tar", 1, 5, "progress"))
                application.events.publish(InstallProgress(1, 5, "install"))
            application.events.wait_for_idle()
        self.assertEqual(1, len(scheduled), "state events must collapse into one render")
        scheduled[0]()
        frontend_obj.window.render.assert_called_once_with(application.snapshot.return_value)

    def test_loading_then_state_event_renders_instead_of_status_page(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.window = MagicMock()
        scheduled = []
        with patch("minigalaxy.ui.frontend.GLib") as glib:
            glib.idle_add.side_effect = lambda callback, *args: scheduled.append(callback)
            application.events.publish(LibraryLoading("refresh"))
            application.events.publish(LibraryUpdated((1,)))
            application.events.wait_for_idle()
        self.assertEqual(1, len(scheduled))
        scheduled[0]()
        frontend_obj.window.render.assert_called_once()
        frontend_obj.window.set_loading.assert_not_called()

    def test_error_event_shows_error(self):
        application, frontend_obj = self.make_frontend()
        with patch.object(frontend_obj, "show_error") as show_error:
            application.events.publish(Error("Broken", "details"))
            application.events.wait_for_idle()
        show_error.assert_called_once_with("Broken", "details")

    def test_login_required_event_is_informational(self):
        application, frontend_obj = self.make_frontend()
        with patch.object(frontend_obj, "request_login", return_value="the-code") as request:
            application.events.publish(LoginRequired("https://auth.example", "https://app.example"))
            application.events.wait_for_idle()
        request.assert_not_called()
        application.login.assert_not_called()

    def test_login_completed_renders_and_notifies(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.window = MagicMock()
        with patch.object(frontend_obj, "show_notification") as notify:
            application.events.publish(LoginCompleted("alice", True))
            application.events.wait_for_idle()
        frontend_obj.window.render.assert_called_once_with(application.snapshot.return_value)
        notify.assert_called_once()

    def test_migration_event_displays_report(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.window = MagicMock()
        frontend_obj.preferences = MagicMock()
        with patch.object(frontend, "show_info") as show_info, \
                patch.object(frontend_obj, "show_notification") as notify:
            application.events.publish(MigrationFinished(report=None, message="Migrated 2 games"))
            application.events.wait_for_idle()
        frontend_obj.window.set_migration_report.assert_called_once_with("Migrated 2 games")
        frontend_obj.preferences.set_report.assert_called_once_with("Migrated 2 games")
        self.assertEqual("Migrated 2 games", frontend_obj.migration_report)
        show_info.assert_called_once()
        notify.assert_called_once_with("Migrated 2 games")

    def test_closed_frontend_stops_receiving_events(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.window = MagicMock()
        frontend_obj.close()
        frontend_obj.window.render.reset_mock()
        application.events.publish(LibraryUpdated((1,)))
        application.events.wait_for_idle()
        frontend_obj.window.render.assert_not_called()

    def test_game_commands_dispatch_to_core(self):
        application, frontend_obj = self.make_frontend()
        for action, expected in (
            ("download", "download_game"),
            ("install", "install_game"),
            ("update", "update_game"),
            ("uninstall", "uninstall_game"),
            ("launch", "launch_game"),
        ):
            with self.subTest(action):
                getattr(frontend_obj, "_dispatch")(action, game_id=12)
                getattr(application, expected).assert_called_once_with(12)
        frontend_obj._dispatch("cancel", game_id=12, download_id="save.tar")
        application.cancel_download.assert_called_once_with(12, "save.tar")

    def test_setting_commands_dispatch_to_core(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj._dispatch("refresh")
        frontend_obj._dispatch("filters", search="hero", installed_only=True)
        frontend_obj._dispatch("login")
        frontend_obj._dispatch("logout")
        frontend_obj._dispatch("runtime", name="custom", path="/opt/wine")
        frontend_obj._dispatch("migrate")
        application.refresh_library.assert_called_once_with()
        application.set_filters.assert_called_once_with(search="hero", installed_only=True)
        application.login.assert_called_once_with()
        application.logout.assert_called_once_with()
        application.set_compat_runtime.assert_called_once_with("custom", "/opt/wine")
        application.migrate.assert_called_once_with(dry_run=False)

    def test_per_game_runtime_dispatch_reaches_core(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj._dispatch("game_runtime", game_id=5, name="custom", path="/builds/x")
        application.set_game_compat_runtime.assert_called_once_with(5, "custom", "/builds/x")

    def test_bypass_dispatch_reaches_core(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj._dispatch("game_bypass", game_id=5, enabled=True)
        application.set_game_wrapper_bypass.assert_called_once_with(5, True)

    def test_variables_dispatch_reaches_core(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj._dispatch("game_variables", game_id=5, value="__GL_ExtensionStringVersion=17700")
        application.set_game_variables.assert_called_once_with(5, "__GL_ExtensionStringVersion=17700")

    def test_game_options_action_opens_a_dialog(self):
        application, frontend_obj = self.make_frontend()
        application.game_compat_runtime.return_value = ("custom", "/builds/x")
        application.game_variables.return_value = "FOO=1"
        application.compatibility.runtime_choices.return_value = []
        frontend_obj.window = MagicMock()

        dialog = frontend_obj._dispatch("game_options", game_id=5)

        application.game_compat_runtime.assert_called_once_with(5)
        application.game_variables.assert_called_once_with(5)
        dialog.variables_row.set_text.assert_called_once_with("FOO=1")
        self.assertIsNotNone(dialog)
        self.assertIs(dialog, frontend_obj.game_options[5])

    def test_game_options_without_a_game_id_is_a_no_op(self):
        _application, frontend_obj = self.make_frontend()
        self.assertIsNone(frontend_obj._dispatch("game_options"))

    def test_reopening_game_options_replaces_the_dialog(self):
        application, frontend_obj = self.make_frontend()
        application.game_compat_runtime.return_value = ("", "")
        application.compatibility.runtime_choices.return_value = []
        frontend_obj.window = MagicMock()

        first = frontend_obj._dispatch("game_options", game_id=5)
        with patch.object(first, "close") as close:
            second = frontend_obj._dispatch("game_options", game_id=5)

        close.assert_called_once()
        self.assertIsNot(first, second)

    def test_notification_and_url_use_gio(self):
        application, frontend_obj = self.make_frontend()
        frontend_obj.show_notification("Done")
        notification = Gio.Notification.new.return_value
        notification.set_body.assert_called_once_with("Done")
        frontend_obj.app.send_notification.assert_called_once_with(None, notification)
        frontend_obj.open_url("https://example.invalid")
        Gio.AppInfo.launch_default_for_uri.assert_called_once_with("https://example.invalid", None)

    def test_worker_thread_calls_are_marshalled(self):
        application, frontend_obj = self.make_frontend()
        errors = []

        def call_from_worker():
            try:
                frontend_obj.show_notification("from worker")
            except Exception as error:
                errors.append(error)

        thread = threading.Thread(target=call_from_worker)
        thread.start()
        thread.join(timeout=5)
        self.assertFalse(errors, errors)
        self.assertFalse(thread.is_alive())
        Gio.Notification.new.return_value.set_body.assert_called_with("from worker")

    def test_window_filters_and_renders_snapshot(self):
        view = GameView(game_id=7, name="A Game", state=State.INSTALLED)
        snapshot = StoreSnapshot(
            games=(view,),
            filters=Filters(search="a"),
            auth=AuthInfo(status=AuthStatus.SIGNED_IN, username="alice"),
        )
        application, frontend_obj = self.make_frontend(snapshot)
        dispatch = MagicMock()
        actions = {key: MagicMock() for key in ("login", "preferences", "about", "quit")}
        main = window.MainWindow(frontend_obj.app, dispatch, actions)
        main.render(snapshot)
        self.assertEqual("alice", main.window_title.set_subtitle.call_args.args[0])
        self.assertEqual("Log out", main.login_button.set_label.call_args.args[0])
        self.assertEqual(1, main.library_grid.insert.call_count)
        main.search_entry.get_text.return_value = "hero"
        main._on_search_changed(main.search_entry)
        dispatch.assert_called_with("filters", search="hero")
        main._on_login()
        actions["login"].assert_called_once_with()

    def test_search_changes_are_debounced(self):
        application, frontend_obj = self.make_frontend()
        dispatch = MagicMock()
        actions = {key: MagicMock() for key in ("login", "preferences", "about", "quit")}
        main = window.MainWindow(frontend_obj.app, dispatch, actions)
        with patch("minigalaxy.ui.window.GLib") as glib:
            glib.timeout_add.return_value = 42
            main._on_search_changed(main.search_entry)
            main._on_search_changed(main.search_entry)
            glib.source_remove.assert_called_once_with(42)
            callback = glib.timeout_add.call_args.args[1]
            self.assertFalse(callback("hero"))
        dispatch.assert_called_once_with("filters", search="hero")

    def test_render_keeps_identical_search_text(self):
        view = GameView(game_id=7, name="A Game", state=State.INSTALLED)
        snapshot = StoreSnapshot(games=(view,), filters=Filters(search="a"))
        application, frontend_obj = self.make_frontend(snapshot)
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        main.search_entry.get_text.return_value = "a"
        main.render(snapshot)
        main.search_entry.set_text.assert_not_called()

    def test_unchanged_tiles_are_not_rerendered(self):
        application, frontend_obj = self.make_frontend()
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        snapshot = StoreSnapshot(games=(GameView(game_id=7, name="A Game", state=State.INSTALLED),))
        main.render(snapshot)
        tile = main._tiles[7]
        tile.main_button.set_label.reset_mock()
        main.render(snapshot)
        tile.main_button.set_label.assert_not_called()

    def test_render_updates_existing_tiles_instead_of_rebuilding(self):
        application, frontend_obj = self.make_frontend()
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        main.render(StoreSnapshot(games=(GameView(game_id=7, name="A Game", state=State.INSTALLED),)))
        tile = main._tiles[7]
        self.assertEqual(1, main.library_grid.insert.call_count)

        main.render(StoreSnapshot(games=(GameView(game_id=7, name="A Game", state=State.UPDATABLE),)))
        main.render(StoreSnapshot(games=(GameView(game_id=7, name="A Game", state=State.UPDATABLE),)))
        self.assertEqual(1, main.library_grid.insert.call_count, "unchanged games must not be rebuilt")
        main.library_grid.remove.assert_not_called()
        self.assertIs(tile, main._tiles[7])
        self.assertEqual("Update", tile.main_button.set_label.call_args.args[0])

    def test_render_removes_tiles_that_left_the_library(self):
        application, frontend_obj = self.make_frontend()
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        main.render(StoreSnapshot(games=(GameView(game_id=7, name="A Game", state=State.INSTALLED),)))
        tile = main._tiles[7]
        main.render(StoreSnapshot(games=()))
        main.library_grid.remove.assert_called_once_with(tile.widget)
        self.assertNotIn(7, main._tiles)

    def test_render_inserts_new_tiles_at_their_sorted_position(self):
        application, frontend_obj = self.make_frontend()
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        first = GameView(game_id=1, name="B Game", state=State.DOWNLOADABLE)
        main.render(StoreSnapshot(games=(first,)))
        later = GameView(game_id=2, name="A Game", state=State.DOWNLOADABLE)
        main.render(StoreSnapshot(games=(later, first)))
        positions = [call.args[1] for call in main.library_grid.insert.call_args_list]
        self.assertEqual(2, len(positions), "only the newly discovered game is inserted")
        self.assertEqual(0, positions[-1], "A Game sorts before B Game, so it goes to index 0")

    def test_render_updates_download_rows_in_place(self):
        application, frontend_obj = self.make_frontend()
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        view = frontend_module_download_view()
        main.render(StoreSnapshot(downloads=(view,)))
        row = main._download_rows["save.tar"]
        self.assertEqual(1, main.download_list.append.call_count)
        main.render(StoreSnapshot(downloads=(
            frontend_module_download_view(progress=80),
        )))
        self.assertEqual(1, main.download_list.append.call_count)
        self.assertIs(row, main._download_rows["save.tar"])
        row.progress_bar.set_fraction.assert_called_with(0.8)

    def test_game_tile_dispatches_actions(self):
        dispatch = MagicMock()
        tile = gametile.GameTile(GameView(game_id=7, name="A Game", state=State.INSTALLED), dispatch)
        self.assertEqual("Launch", tile.main_button.set_label.call_args.args[0])
        tile._on_main()
        dispatch.assert_called_with("launch", game_id=7, download_id="")
        tile._on_secondary()
        dispatch.assert_called_with("uninstall", game_id=7)

        downloading = gametile.GameTile(
            GameView(game_id=8, name="Downloading", state=State.DOWNLOADING, progress=42),
            dispatch,
        )
        downloading.set_download_id("installer.exe")
        downloading._on_main()
        dispatch.assert_called_with("cancel", game_id=8, download_id="installer.exe")
        downloading.progress_bar.set_fraction.assert_called_with(0.42)

    def test_view_switches_only_on_download_transitions(self):
        """Auto-switching is a convenience, not the only way to change pages.

        Re-asserting the downloads page on every render is what made a stranded
        row impossible to escape from.
        """
        application, frontend_obj = self.make_frontend()
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        game = GameView(game_id=1, name="A Game", state=State.INSTALLED)
        view = frontend_module_download_view()

        main.render(StoreSnapshot(games=(game,)))
        main.view_stack.set_visible_child_name.reset_mock()

        main.render(StoreSnapshot(games=(game,), downloads=(view,)))
        self.assertEqual("downloads", main.view_stack.set_visible_child_name.call_args.args[0])

        main.view_stack.set_visible_child_name.reset_mock()
        main.render(StoreSnapshot(games=(game,), downloads=(frontend_module_download_view(progress=60),)))
        main.view_stack.set_visible_child_name.assert_not_called()

        main.render(StoreSnapshot(games=(game,)))
        self.assertEqual("library", main.view_stack.set_visible_child_name.call_args.args[0])

    def test_loading_page_is_left_when_the_library_arrives(self):
        application, frontend_obj = self.make_frontend()
        main = window.MainWindow(frontend_obj.app, MagicMock(),
                                 {key: MagicMock() for key in ("login", "preferences", "about", "quit")})
        game = GameView(game_id=1, name="A Game", state=State.INSTALLED)
        main.view_stack.get_visible_child_name.return_value = "status"
        main.view_stack.set_visible_child_name.reset_mock()

        main.render(StoreSnapshot(games=(game,)))

        self.assertEqual("library", main.view_stack.set_visible_child_name.call_args.args[0])

    def test_download_row_dispatches_cancel(self):
        dispatch = MagicMock()
        row = download_list.DownloadRow(
            frontend_module_download_view(), dispatch
        )
        row._on_cancel()
        dispatch.assert_called_once_with("cancel", game_id=7, download_id="save.tar")
        row.progress_bar.set_fraction.assert_called_with(0.25)

    def test_login_browser_extracts_code(self):
        redirect = "https://app.example/callback"
        self.assertEqual(
            "abc", browser.LoginBrowser.extract_code(f"{redirect}?code=abc", redirect)
        )
        self.assertEqual(
            "xyz", browser.LoginBrowser.extract_code(f"{redirect}#code=xyz", redirect)
        )
        self.assertIsNone(browser.LoginBrowser.extract_code("https://elsewhere/?code=abc", redirect))
        self.assertIsNone(browser.LoginBrowser.extract_code(redirect, redirect))

    def test_login_browser_navigation_finishes_flow(self):
        login = browser.LoginBrowser("https://auth.example", "https://app.example/callback")
        web_view = MagicMock()
        web_view.get_uri.return_value = "https://app.example/callback?code=ok"
        loop = MagicMock()
        loop.is_running.return_value = True
        login._loop = loop
        login._on_uri_changed(web_view, None)
        self.assertEqual("ok", login.code)
        loop.quit.assert_called_once_with()

    def test_login_browser_popup_uses_related_view(self):
        login = browser.LoginBrowser("https://auth.example")
        related = login._on_create(MagicMock())
        self.assertIsNotNone(related)
        self.assertEqual(1, len(login._popups))

    def test_preferences_dispatches_runtime_and_filters(self):
        dispatch = MagicMock()
        dialog = preferences.PreferencesDialog(
            dispatch=dispatch,
            runtimes=[SimpleNamespace(key="GE-Proton", name="GE-Proton")],
            current_runtime="GE-Proton",
            filters=Filters(),
        )
        dispatch.assert_not_called()
        dialog._on_runtime_changed()
        dispatch.assert_called_with("runtime", name="GE-Proton", path="")
        dialog.runtime_row.get_selected.return_value = 1
        dialog.path_row.get_text.return_value = "/opt/runtime"
        dialog._on_path_changed()
        dispatch.assert_called_with("runtime", name="custom", path="/opt/runtime")
        dialog.hidden_row.get_active.return_value = True
        dialog._on_filter_changed()
        dispatch.assert_called_with("filters", installed_only=False, show_hidden=True)
        dialog.set_report("Migrated 1 game")
        self.assertEqual("Migrated 1 game", dialog.report_label.set_label.call_args.args[0])


def frontend_module_download_view(progress=25):
    from minigalaxy.core.presentation import DownloadView

    return DownloadView(
        download_id="save.tar", game_id=7, name="A Game", progress=progress, state="active"
    )


def game_option_runtimes():
    return [
        SimpleNamespace(key="GE-Proton", name="GE-Proton (latest)", path="GE-Proton"),
        SimpleNamespace(key="custom", name="Custom path", path=""),
        SimpleNamespace(key="custom", name="GE-Proton10-34", path="/builds/GE-Proton10-34"),
    ]


class GameOptionsDialogTest(TestCase):
    """The per-game runtime picker, built on the stubbed GI repository."""

    def _dialog(self, current=("", ""), dispatch=None):
        dialog = game_options.GameOptionsDialog(
            dispatch or MagicMock(), 7, "Alpha", game_option_runtimes(), current
        )
        self.addCleanup(dialog.close)
        return dialog

    def test_dialog_is_titled_after_the_game(self):
        self.assertEqual("Alpha", self._dialog().dialog.set_title.call_args.args[0])

    def test_path_row_is_hidden_for_the_global_default(self):
        self._dialog().path_row.set_visible.assert_called_with(False)

    def test_path_row_is_shown_for_the_custom_entry(self):
        dialog = self._dialog(current=("custom", "/somewhere/else"))
        dialog.path_row.set_visible.assert_called_with(True)
        dialog.path_row.set_text.assert_called_with("/somewhere/else")

    def test_selecting_a_build_dispatches_it(self):
        dispatch = MagicMock()
        dialog = self._dialog(dispatch=dispatch)
        dialog.runtime_row.get_selected.return_value = 2

        dialog._on_runtime_changed()

        dispatch.assert_called_once_with(
            "game_runtime", game_id=7, name="custom", path="/builds/GE-Proton10-34"
        )

    def test_selecting_the_global_default_clears_the_override(self):
        dispatch = MagicMock()
        dialog = self._dialog(current=("custom", "/builds/GE-Proton10-34"), dispatch=dispatch)
        dialog.runtime_row.get_selected.return_value = 0

        dialog._on_runtime_changed()

        dispatch.assert_called_once_with("game_runtime", game_id=7, name="", path="")

    def test_typing_a_path_dispatches_it(self):
        dispatch = MagicMock()
        dialog = self._dialog(current=("custom", "/somewhere/else"), dispatch=dispatch)
        dialog.runtime_row.get_selected.return_value = 3
        dialog.path_row.get_text.return_value = "/typed/path"

        dialog._on_path_changed()

        dispatch.assert_called_once_with(
            "game_runtime", game_id=7, name="custom", path="/typed/path"
        )

    def test_typing_a_path_is_ignored_for_other_entries(self):
        dispatch = MagicMock()
        dialog = self._dialog(dispatch=dispatch)
        dialog.runtime_row.get_selected.return_value = 1

        dialog._on_path_changed()

        dispatch.assert_not_called()

    def test_bypass_switch_is_preselected(self):
        dialog = game_options.GameOptionsDialog(
            MagicMock(), 7, "Alpha", game_option_runtimes(), ("", ""), bypass=True
        )
        self.addCleanup(dialog.close)
        dialog.bypass_row.set_active.assert_called_with(True)

    def test_bypass_defaults_to_off(self):
        self._dialog().bypass_row.set_active.assert_called_with(False)

    def test_stored_variables_are_preselected(self):
        dialog = game_options.GameOptionsDialog(
            MagicMock(), 7, "Alpha", game_option_runtimes(), ("", ""), variables="FOO=1"
        )
        self.addCleanup(dialog.close)

        dialog.variables_row.set_text.assert_called_with("FOO=1")

    def test_no_variables_leave_the_entry_empty(self):
        self._dialog().variables_row.set_text.assert_not_called()

    def test_closing_saves_changed_variables(self):
        dispatch = MagicMock()
        dialog = self._dialog(dispatch=dispatch)
        dialog.variables_row.get_text.return_value = "__GL_ExtensionStringVersion=17700\n"

        dialog._save_variables()

        dispatch.assert_called_once_with(
            "game_variables", game_id=7, value="__GL_ExtensionStringVersion=17700"
        )

    def test_closing_without_changes_writes_nothing(self):
        dispatch = MagicMock()
        dialog = game_options.GameOptionsDialog(
            dispatch, 7, "Alpha", game_option_runtimes(), ("", ""), variables="FOO=1"
        )
        self.addCleanup(dialog.close)
        dialog.variables_row.get_text.return_value = "FOO=1"

        dialog._save_variables()

        dispatch.assert_not_called()

    def test_variables_are_not_saved_while_typing(self):
        dispatch = MagicMock()
        dialog = self._dialog(dispatch=dispatch)
        dialog.variables_row.get_text.return_value = "FOO"  # an invalid prefix

        dialog.dialog.connect.assert_any_call("closed", dialog._save_variables)
        dispatch.assert_not_called()

    def test_toggling_bypass_dispatches_it(self):
        dispatch = MagicMock()
        dialog = self._dialog(dispatch=dispatch)
        dialog.bypass_row.get_active.return_value = True

        dialog._on_bypass_changed()

        dispatch.assert_called_once_with("game_bypass", game_id=7, enabled=True)
