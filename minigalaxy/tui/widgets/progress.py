"""Download and install progress display."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Label, ProgressBar, Static

from minigalaxy.tui.widgets.game_list import state_label


class ProgressView(Vertical):
    """Shows the most recent download or install activity."""

    def compose(self) -> ComposeResult:
        yield Label("Activity")
        yield ProgressBar(id="activity-bar", total=100, show_eta=False)
        yield Static("No activity", id="activity-detail")

    def show(self, game_id: int, progress: int, stage: str = "", message: str = "") -> None:
        self.query_one("#activity-bar", ProgressBar).update(progress=max(0, min(100, progress)))
        detail = f"Game {game_id}: {stage or state_label(stage)} {progress}%"
        if message:
            detail = f"{detail} - {message}"
        self.query_one("#activity-detail", Static).update(detail)

    def clear(self, message: str = "No activity") -> None:
        self.query_one("#activity-bar", ProgressBar).update(progress=0)
        self.query_one("#activity-detail", Static).update(message)
