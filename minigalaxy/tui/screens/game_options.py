"""Per-game compatibility runtime screen."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, Select, Static

from minigalaxy.compat.selection import build_selections, selection_index

GAME_OPTIONS_CSS = """
#game-options {
    width: 70%;
    max-width: 70;
    height: auto;
    border: round $accent;
    background: $surface;
    padding: 1 2;
}
#game-options Select, #game-options Input {
    margin-bottom: 1;
}
"""


class GameOptionsScreen(ModalScreen[None]):
    """Pick a compatibility runtime for one game, or clear the override."""

    CSS = GAME_OPTIONS_CSS
    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("ctrl+s", "save", "Save", show=True),
    ]

    def __init__(self, game_id: int, game_name: str = "") -> None:
        super().__init__()
        self.game_id = game_id
        self.game_name = game_name
        self._selections = [("", "", "")]

    def _application(self):
        return getattr(self.app, "application", None)

    def _choices(self):
        compatibility = getattr(self._application(), "compatibility", None)
        loader = getattr(compatibility, "runtime_choices", None)
        return loader() if callable(loader) else []

    def _current(self) -> tuple[str, str]:
        reader = getattr(self._application(), "game_compat_runtime", None)
        if not callable(reader):
            return ("", "")
        try:
            return reader(self.game_id)
        except Exception:
            return ("", "")

    def _bypass_enabled(self) -> bool:
        reader = getattr(self._application(), "game_wrapper_bypass", None)
        if not callable(reader):
            return False
        try:
            return bool(reader(self.game_id))
        except Exception:
            return False

    def _variables(self) -> str:
        reader = getattr(self._application(), "game_variables", None)
        if not callable(reader):
            return ""
        try:
            return str(reader(self.game_id) or "")
        except Exception:
            return ""

    def compose(self) -> ComposeResult:
        self._selections = build_selections(self._choices())
        key, path = self._current()
        index = selection_index(self._selections, key, path)
        options = [(label, position) for position, (_k, _p, label) in enumerate(self._selections)]

        with Vertical(id="game-options"):
            yield Static(f"[bold]Compatibility for {self.game_name or self.game_id}[/]")
            yield Label("Runtime")
            yield Select(options, value=index, allow_blank=False, id="runtime")
            yield Label("Runtime path (custom installs)")
            yield Input(value=path, placeholder="/path/to/runtime", id="runtime-path")
            yield Checkbox(
                "Bypass dgVoodoo (applied on next launch)",
                value=self._bypass_enabled(),
                id="bypass",
            )
            yield Label("Variables (NAME=value, space separated)")
            yield Input(
                value=self._variables(),
                placeholder="DXVK_HUD=fps",
                id="variables",
            )
            with Vertical():
                yield Button("Save", id="save", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.action_save()
        else:
            self.action_cancel()

    def selected_index(self) -> int:
        value = self.query_one("#runtime", Select).value
        return value if isinstance(value, int) else 0

    def select_runtime(self, index: int) -> None:
        """Select an entry by position; used by keyboard tests and scripts."""
        self.query_one("#runtime", Select).value = index

    def action_save(self) -> None:
        index = self.selected_index()
        key, path, _label = self._selections[index] if 0 <= index < len(self._selections) else ("", "", "")
        if key == self._selections[-1][0] and index == len(self._selections) - 1:
            path = self.query_one("#runtime-path", Input).value.strip()
        name = self.game_name or self.game_id
        self.app.run_command(
            "set_game_compat_runtime", f"Saving compatibility for {name}", self.game_id, key, path
        )
        bypass = self.query_one("#bypass", Checkbox).value
        self.app.run_command(
            "set_game_wrapper_bypass", f"Saving compatibility for {name}", self.game_id, bypass
        )
        variables = self.query_one("#variables", Input).value.strip()
        self.app.run_command(
            "set_game_variables", f"Saving compatibility for {name}", self.game_id, variables
        )
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)
