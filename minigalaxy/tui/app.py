"""Textual frontend: renders core snapshots and forwards keys as core commands."""

from __future__ import annotations

import contextlib
import sys
import threading
import time
import webbrowser
from typing import Any, Callable

from textual.app import App
from textual.binding import Binding

from minigalaxy.core.events import (
    DownloadProgress,
    Error,
    Event,
    GameStateChanged,
    InstallProgress,
    LibraryLoading,
    LibraryUpdated,
    LoginCompleted,
    LoginRequired,
    MigrationFinished,
)

from .screens.dialogs import ConfirmScreen, ErrorScreen, LoginScreen
from .screens.library import LibraryScreen
from .screens.preferences import PreferencesScreen

EVENT_TYPES: tuple[type[Event], ...] = (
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


class TuiFrontend(App[None]):
    """Frontend implementation backed by :class:`MinigalaxyApplication`."""

    TITLE = "Minigalaxy"
    BINDINGS = [
        Binding("r", "refresh_library", "Refresh", show=True),
        Binding("l", "login", "Log in", show=True),
        Binding("o", "logout", "Log out", show=True),
        Binding("p", "preferences", "Preferences", show=True),
        Binding("q", "quit", "Quit", show=True),
    ]

    _EVENT_HANDLERS = {
        LibraryLoading: "_event_library_loading",
        LibraryUpdated: "_event_library_updated",
        GameStateChanged: "_event_game_state_changed",
        DownloadProgress: "_event_download_progress",
        InstallProgress: "_event_install_progress",
        LoginRequired: "_event_login_required",
        LoginCompleted: "_event_login_completed",
        MigrationFinished: "_event_migration_finished",
        Error: "_event_error",
    }

    def __init__(self, application) -> None:
        super().__init__()
        self.application = application
        self._ui_thread: threading.Thread | None = None
        self._library: LibraryScreen | None = None
        self._subscriptions = []

    def on_mount(self) -> None:
        self._ui_thread = threading.current_thread()
        self._library = LibraryScreen()
        self.install_screen(self._library, "library")
        self.push_screen("library")
        for event_type in EVENT_TYPES:
            subscription = self.application.events.subscribe(event_type, self._handle_core_event)
            self._subscriptions.append(subscription)
        self.call_later(self.refresh_snapshot)

    def on_unmount(self) -> None:
        for subscription in self._subscriptions:
            self.application.events.unsubscribe(subscription)
        self._subscriptions.clear()

    def run_command(self, method: str, message: str, *args) -> Any:
        """Dispatch one core command and refresh the snapshot when it finishes."""
        if self._library is not None:
            self._library.set_status(message)
        future = getattr(self.application, method)(*args)
        if hasattr(future, "add_done_callback"):
            future.add_done_callback(self._command_finished)
        return future

    def _command_finished(self, future) -> None:
        with contextlib.suppress(Exception):
            future.result()
        if self.is_running:
            if self._on_ui_thread():
                self.refresh_snapshot()
            else:
                with contextlib.suppress(RuntimeError):
                    self.call_from_thread(self.refresh_snapshot)

    def refresh_snapshot(self) -> None:
        if self._library is not None:
            self._library.render_snapshot(self.application.snapshot())

    def action_refresh_library(self) -> None:
        self.run_command("refresh_library", "Refreshing library")

    def action_login(self) -> None:
        self.run_command("login", "Logging in")

    def action_logout(self) -> None:
        self.run_command("logout", "Logging out")

    def action_preferences(self) -> None:
        self.push_screen(PreferencesScreen())

    def action_quit(self) -> None:
        self.exit()

    def _handle_core_event(self, event: Event) -> None:
        if not self.is_running:
            return
        with contextlib.suppress(RuntimeError):
            self.call_from_thread(self._render_core_event, event)

    def _render_core_event(self, event: Event) -> None:
        name = self._EVENT_HANDLERS.get(type(event))
        if name is not None:
            getattr(self, name)(event)

    def _set_status(self, message: str) -> None:
        if self._library is not None:
            self._library.set_status(message)

    def _event_library_loading(self, event: LibraryLoading) -> None:
        self._set_status(f"Loading library: {event.reason or 'fetching games'}")

    def _event_library_updated(self, event: LibraryUpdated) -> None:
        self.refresh_snapshot()
        self._set_status("Offline mode" if event.offline else "Library updated")

    def _event_game_state_changed(self, event: GameStateChanged) -> None:
        if self._library is not None:
            self._library.game_list.update_game(event.game_id, event.state, event.progress)
        self._set_status(f"Game {event.game_id}: {event.state.name} {event.progress}%")

    def _event_download_progress(self, event: DownloadProgress) -> None:
        if self._library is not None:
            self._library.show_download(event.game_id, event.progress, event.state)

    def _event_install_progress(self, event: InstallProgress) -> None:
        if self._library is not None:
            self._library.show_install(
                event.game_id, event.progress, event.stage, event.message
            )

    def _event_login_required(self, event: LoginRequired) -> None:
        self._set_status(f"Login required: {event.auth_url}")

    def _event_login_completed(self, event: LoginCompleted) -> None:
        self._set_status(f"Signed in as {event.username}" if event.success else "Login failed")
        self.refresh_snapshot()

    def _event_migration_finished(self, event: MigrationFinished) -> None:
        self.show_notification(event.message)

    def _event_error(self, event: Error) -> None:
        self.show_error(event.message, event.detail)

    def _on_ui_thread(self) -> bool:
        return self._ui_thread is not None and threading.current_thread() is self._ui_thread

    def _can_show_modal(self) -> bool:
        return self.is_running and self._library is not None

    def _run_dialog(self, factory: Callable, timeout: float) -> Any:
        """Show a modal from a core worker thread and block for its result."""
        results: list[Any] = []
        done = threading.Event()

        def present() -> None:
            def store(value):
                results.append(value)
                done.set()

            self.push_screen(factory(), store)

        self.call_from_thread(present)
        deadline = time.monotonic() + timeout
        while not done.is_set():
            if not self.is_running or time.monotonic() >= deadline:
                return None
            done.wait(0.1)
        return results[0] if results else None

    @staticmethod
    def _console_code() -> str | None:
        try:
            code = input("Paste the authorization code (empty to cancel): ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        return code or None

    @staticmethod
    def _console_question(message: str) -> bool:
        try:
            answer = input(f"{message} [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return False
        return answer in ("y", "yes")

    # Frontend protocol -------------------------------------------------

    def run(self) -> None:
        super().run()

    def close(self) -> None:
        if not self.is_running:
            return
        if self._on_ui_thread():
            self.exit()
        else:
            with contextlib.suppress(RuntimeError):
                self.call_from_thread(self.exit)

    def show_error(self, message: str, detail: str = "") -> None:
        if not self._can_show_modal():
            print(f"Error: {message}\n{detail}".rstrip(), file=sys.stderr, flush=True)
        elif self._on_ui_thread():
            self.push_screen(ErrorScreen(message, detail))
        else:
            def present() -> None:
                self.push_screen(ErrorScreen(message, detail))

            self.call_from_thread(present)

    def ask_question(self, message: str) -> bool:
        if not self._can_show_modal() or self._on_ui_thread():
            return self._console_question(message)
        return bool(self._run_dialog(lambda: ConfirmScreen(message), timeout=120))

    def request_login(self, auth_url: str, redirect_url: str = "") -> str | None:
        print(f"Open this URL to log in: {auth_url}", flush=True)
        if redirect_url:
            print(f"Redirect URL: {redirect_url}", flush=True)
        self.open_url(auth_url)
        if self._can_show_modal() and not self._on_ui_thread():
            code = self._run_dialog(lambda: LoginScreen(auth_url, redirect_url), timeout=300)
            return code.strip() if isinstance(code, str) and code.strip() else None
        return self._console_code()

    def show_notification(self, message: str) -> None:
        if not self._can_show_modal():
            print(message, flush=True)
        elif self._on_ui_thread():
            self._set_status(message)
        else:
            self.call_from_thread(self._set_status, message)

    def open_url(self, url: str) -> None:
        with contextlib.suppress(Exception):
            webbrowser.open(url)
