"""Keyboard-driven game list widget."""

from __future__ import annotations

from dataclasses import replace

from textual.binding import Binding
from textual.widgets import DataTable

_ACTIVE_STATES = frozenset({
    "DOWNLOADING", "INSTALLING", "UPDATING", "VERIFYING", "QUEUED", "UNINSTALLING",
})


def state_label(state) -> str:
    name = getattr(state, "name", str(state))
    return name.replace("_", " ").title()


def progress_label(state, progress: int) -> str:
    name = getattr(state, "name", str(state))
    return f"{progress}%" if name in _ACTIVE_STATES else ""


class GameListView(DataTable):
    """Renders immutable GameView snapshots; never calls core commands itself."""

    BINDINGS = [Binding("enter", "launch", "Launch", show=False)]

    def __init__(self) -> None:
        super().__init__(show_header=True, zebra_stripes=True, cursor_type="row")
        self._games = {}
        self._order: tuple[int, ...] = ()

    def on_mount(self) -> None:
        self._ensure_columns()

    def _ensure_columns(self) -> None:
        if self.columns:
            return
        self.add_column("Game", key="name")
        self.add_column("State", key="state")
        self.add_column("Progress", key="progress")
        self.add_column("Info", key="info")

    def set_games(self, games) -> None:
        self._ensure_columns()
        self.clear()
        self._games = {game.game_id: game for game in games}
        self._order = tuple(game.game_id for game in games)
        for game in games:
            self.add_row(
                game.name,
                state_label(game.state),
                progress_label(game.state, game.progress),
                self._info(game),
                key=str(game.game_id),
            )
        if self._order:
            self.move_cursor(row=0)

    @staticmethod
    def _info(game) -> str:
        if game.update_available:
            return "update available"
        if game.message:
            return game.message
        return "hidden" if game.hidden else ""

    def update_game(self, game_id: int, state=None, progress: int | None = None) -> None:
        game = self._games.get(game_id)
        if game is None:
            return
        changes = {}
        if state is not None:
            changes["state"] = state
        if progress is not None:
            changes["progress"] = progress
        if not changes:
            return
        updated = replace(game, **changes)
        self._games[game_id] = updated
        self.update_cell(str(game_id), "state", state_label(updated.state))
        self.update_cell(str(game_id), "progress", progress_label(updated.state, updated.progress))

    def selected_game(self):
        row = self.cursor_row
        if row < 0 or row >= len(self._order):
            return None
        return self._games.get(self._order[row])

    def action_launch(self) -> None:
        self.screen.action_launch()
