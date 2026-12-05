"""Main library screen for the Textual frontend."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Footer, Header, Static

from minigalaxy.tui.widgets.game_list import GameListView
from minigalaxy.tui.widgets.progress import ProgressView

LIBRARY_CSS = """
#library-body {
    height: 1fr;
}
GameListView {
    width: 2fr;
}
#activity {
    width: 1fr;
    min-width: 24;
    border-left: solid $panel;
    padding-left: 1;
}
#activity ProgressBar {
    height: 1;
}
#status {
    height: 2;
    border-top: solid $accent;
    padding: 0 1;
}
"""


class LibraryScreen(Screen):
    """Renders snapshots and forwards key presses to core commands."""

    CSS = LIBRARY_CSS
    BINDINGS = [
        Binding("d", "download", "Download", show=True),
        Binding("i", "install", "Install", show=True),
        Binding("u", "update", "Update", show=True),
        Binding("x", "uninstall", "Uninstall", show=True),
        Binding("c", "cancel", "Cancel", show=True),
        Binding("s", "options", "Settings", show=True),
    ]

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="library-body"):
            yield GameListView()
            with Vertical(id="activity"):
                yield ProgressView()
        yield Static("", id="status")
        yield Footer()

    @property
    def game_list(self) -> GameListView:
        return self.query_one(GameListView)

    @property
    def progress(self) -> ProgressView:
        return self.query_one(ProgressView)

    def render_snapshot(self, snapshot) -> None:
        self.snapshot = snapshot
        self.game_list.set_games(snapshot.games)
        auth = snapshot.auth
        parts = [getattr(auth.status, "name", str(auth.status)).replace("_", " ").title()]
        if auth.username:
            parts.append(auth.username)
        parts.append(f"{len(snapshot.games)} games")
        if snapshot.downloads:
            parts.append(f"{len(snapshot.downloads)} downloads")
            download = snapshot.downloads[0]
            self.progress.show(download.game_id, download.progress, download.state, download.name)
        else:
            self.progress.clear()
        if snapshot.offline:
            parts.append("offline")
        self.set_status(" | ".join(parts))

    def set_status(self, message: str) -> None:
        self.query_one("#status", Static).update(message)

    def show_download(self, game_id: int, progress: int, state: str = "") -> None:
        self.progress.show(game_id, progress, state or "Downloading")

    def show_install(self, game_id: int, progress: int, stage: str, message: str) -> None:
        self.progress.show(game_id, progress, stage or "Installing", message)

    def _command(self, method: str, message: str) -> None:
        game = self.game_list.selected_game()
        if game is None:
            self.app.show_notification("Select a game first")
            return
        self.app.run_command(method, f"{message} {game.name}", game.game_id)

    def action_download(self) -> None:
        self._command("download_game", "Downloading")

    def action_install(self) -> None:
        self._command("install_game", "Installing")

    def action_update(self) -> None:
        self._command("update_game", "Updating")

    def action_launch(self) -> None:
        self._command("launch_game", "Launching")

    def action_uninstall(self) -> None:
        self._command("uninstall_game", "Uninstalling")

    def action_cancel(self) -> None:
        self._command("cancel_download", "Canceling download of")

    def action_options(self) -> None:
        game = self.game_list.selected_game()
        if game is None:
            self.app.show_notification("Select a game first")
            return
        from minigalaxy.tui.screens.game_options import GameOptionsScreen

        self.app.push_screen(GameOptionsScreen(game.game_id, game.name))
