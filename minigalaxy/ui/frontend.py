"""GTK 4/libadwaita frontend built on the headless core application."""

import threading
from gettext import gettext as _

from minigalaxy.core.events import (
    DownloadProgress,
    Error,
    GameStateChanged,
    InstallProgress,
    LibraryLoading,
    LibraryUpdated,
    LoginCompleted,
    LoginRequired,
    MigrationFinished,
)
from minigalaxy.core.presentation import AuthStatus
from minigalaxy.css import load_css
from minigalaxy.ui.browser import LoginBrowser
from minigalaxy.ui.dialogs import ask_question, show_about, show_error, show_info
from minigalaxy.ui.game_options import GameOptionsDialog
from minigalaxy.ui.gtk import Adw, Gio, GLib
from minigalaxy.ui.preferences import PreferencesDialog
from minigalaxy.ui.window import MainWindow

APPLICATION_ID = "io.github.sharkwouter.Minigalaxy"
EVENT_TYPES = (
    LibraryLoading,
    LibraryUpdated,
    GameStateChanged,
    DownloadProgress,
    InstallProgress,
    LoginRequired,
    LoginCompleted,
    MigrationFinished,
    Error,
)
GAME_COMMANDS = {
    "download": "download_game",
    "install": "install_game",
    "update": "update_game",
    "uninstall": "uninstall_game",
    "launch": "launch_game",
    "cancel": "cancel_download",
}
# Events that only change renderable state. They arrive in bursts, so they are
# coalesced into a single render instead of one full re-render per event.
STATE_EVENTS = (LibraryUpdated, GameStateChanged, DownloadProgress, InstallProgress)


class GtkFrontend:
    """Implements Frontend by rendering snapshots and dispatching commands."""

    def __init__(self, application, application_id: str = APPLICATION_ID):
        self.application = application
        self.app = Adw.Application(
            application_id=application_id, flags=Gio.ApplicationFlags.DEFAULT_FLAGS
        )
        self.window = None
        self.preferences = None
        self.game_options = {}
        self.migration_report = ""
        self._closed = False
        self._subscriptions = []
        self._main_thread = threading.current_thread()
        self._snapshot = application.snapshot()
        self._render_scheduled = False
        self._state_dirty = False
        self._loading_reason = None

        Adw.init()
        load_css()
        self.app.connect("activate", self._on_activate)
        self.app.connect("shutdown", self._on_shutdown)
        for event_type in EVENT_TYPES:
            self._subscriptions.append(
                application.events.subscribe(event_type, self._on_event)
            )

    def run(self) -> None:
        self.app.run([])

    def close(self) -> None:
        self._closed = True
        self._unsubscribe()
        if self.window is not None:
            self.window.close()
        self.app.quit()

    def show_error(self, message: str, detail: str = "") -> None:
        self._call_on_main(show_error, self._parent(), message, detail)

    def ask_question(self, message: str) -> bool:
        return self._call_on_main(ask_question, self._parent(), message)

    def request_login(self, auth_url: str, redirect_url: str = "") -> str | None:
        return self._call_on_main(self._request_login, auth_url, redirect_url)

    def show_notification(self, message: str) -> None:
        self._call_on_main(self._send_notification, message)

    def open_url(self, url: str) -> None:
        self._call_on_main(self._open_url, url)

    def _parent(self):
        return self.window.window if self.window is not None else None

    def _request_login(self, auth_url: str, redirect_url: str) -> str | None:
        return LoginBrowser(auth_url, redirect_url, self._parent()).run()

    def _send_notification(self, message: str) -> None:
        notification = Gio.Notification.new(_("Minigalaxy"))
        notification.set_body(message)
        if self.app.get_is_registered():
            self.app.send_notification(None, notification)
        elif self.window is not None:
            self.window.show_toast(message)

    def _open_url(self, url: str) -> None:
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except Exception as error:
            show_error(self._parent(), _("Could not open link"), str(error))

    def _call_on_main(self, function, *args):
        """Run GTK calls on the main loop, even when core calls from a worker."""
        if threading.current_thread() is self._main_thread:
            return function(*args)
        result = {}
        done = threading.Event()

        def invoke():
            try:
                result["value"] = function(*args)
            except Exception as error:
                result["error"] = error
            finally:
                done.set()

        GLib.idle_add(invoke)
        done.wait()
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def _dispatch(self, action: str, game_id: int | None = None, **options):
        command_name = GAME_COMMANDS.get(action)
        if command_name is None:
            return self._dispatch_setting(action, game_id, options)
        if game_id is None:
            return None
        command = getattr(self.application, command_name)
        if action == "cancel":
            return command(game_id, options.get("download_id", ""))
        return command(game_id)

    def _dispatch_setting(self, action: str, game_id: int | None, options: dict):
        if action == "game_runtime":
            return self.application.set_game_compat_runtime(
                game_id, options.get("name", ""), options.get("path", "")
            )
        if action == "game_options":
            return self._open_game_options(game_id)
        if action == "game_bypass":
            return self.application.set_game_wrapper_bypass(
                game_id, options.get("enabled", False)
            )
        if action == "game_variables":
            return self.application.set_game_variables(game_id, options.get("value", ""))
        if action == "runtime":
            return self.application.set_compat_runtime(
                options.get("name", ""), options.get("path", "")
            )
        handlers = {
            "refresh": self.application.refresh_library,
            "filters": lambda: self.application.set_filters(**options),
            "login": self.application.login,
            "logout": self.application.logout,
            "migrate": lambda: self.application.migrate(dry_run=options.get("dry_run", False)),
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Unknown frontend action: {action}")
        return handler()

    def _on_activate(self, *_args) -> None:
        if self.window is not None:
            self.window.present()
            return
        actions = {
            "login": self._on_login,
            "preferences": self._open_preferences,
            "about": self._show_about,
            "quit": self.app.quit,
        }
        self.window = MainWindow(self.app, self._dispatch, actions)
        self.window.present()
        self.render()

    def _on_login(self) -> None:
        snapshot = self.application.snapshot()
        if snapshot.auth.status is AuthStatus.SIGNED_IN:
            self.application.logout()
        else:
            self.application.login()

    def _open_preferences(self) -> None:
        snapshot = self.application.snapshot()
        compatibility = getattr(self.application, "compatibility", None)
        runtimes = compatibility.available_runtimes() if compatibility is not None else ()
        config = getattr(self.application, "config", None)
        current = getattr(config, "compat_runtime", "")
        if self.preferences is None:
            self.preferences = PreferencesDialog(
                self._dispatch, runtimes, current, snapshot.filters
            )
        if self.migration_report:
            self.preferences.set_report(self.migration_report)
        self.preferences.present(self._parent())

    def _open_game_options(self, game_id: int | None):
        if game_id is None:
            return None
        compatibility = getattr(self.application, "compatibility", None)
        choices = compatibility.runtime_choices() if compatibility is not None else ()
        current = self.application.game_compat_runtime(game_id)
        name = ""
        for view in self._snapshot.games:
            if view.game_id == game_id:
                name = view.name
                break

        dialog = self.game_options.get(game_id)
        if dialog is not None:
            dialog.close()
        dialog = GameOptionsDialog(
            self._dispatch,
            game_id,
            name,
            choices,
            current,
            bypass=bool(self.application.game_wrapper_bypass(game_id)),
            variables=self.application.game_variables(game_id),
        )
        self.game_options[game_id] = dialog
        dialog.present(self._parent())
        return dialog

    def _show_about(self) -> None:
        parent = self.window.window if self.window is not None else None
        show_about(parent)

    def _on_event(self, event) -> None:
        if self._closed:
            return
        if isinstance(event, LibraryLoading):
            self._loading_reason = event.reason
            self._schedule_render()
            return
        if isinstance(event, STATE_EVENTS):
            self._state_dirty = True
            self._schedule_render()
            return
        GLib.idle_add(self._handle_event, event)

    def _schedule_render(self) -> None:
        if self._render_scheduled:
            return
        self._render_scheduled = True
        GLib.idle_add(self._flush_render)

    def _flush_render(self) -> bool:
        """Render at most once per main-loop turn, however many events arrived."""
        self._render_scheduled = False
        if self._closed:
            return False
        reason, self._loading_reason = self._loading_reason, None
        dirty, self._state_dirty = self._state_dirty, False
        if dirty:
            self.render()
        elif reason is not None and self.window is not None:
            self.window.set_loading(reason)
        return False

    def _handle_event(self, event) -> None:
        # LoginRequired is informational: the core prompts through request_login().
        if isinstance(event, LoginRequired):
            return
        if isinstance(event, Error):
            self.show_error(event.message, event.detail)
            return
        if isinstance(event, LoginCompleted):
            self.render()
            if event.success and event.username:
                self.show_notification(_("Logged in as {}").format(event.username))
            return
        if isinstance(event, MigrationFinished):
            self.migration_report = event.message
            if self.window is not None:
                self.window.set_migration_report(event.message)
            if self.preferences is not None:
                self.preferences.set_report(event.message)
            show_info(self.window.window if self.window else None, _("Migration report"), event.message)
            self.show_notification(event.message)
            return
        self.render()

    def render(self) -> None:
        self._snapshot = self.application.snapshot()
        if self.window is not None:
            self.window.render(self._snapshot)

    def _on_shutdown(self, *_args) -> None:
        self._unsubscribe()

    def _unsubscribe(self) -> None:
        for subscription in self._subscriptions:
            self.application.events.unsubscribe(subscription)
        self._subscriptions = []
