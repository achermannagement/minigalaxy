"""Compatibility runtime preferences screen."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

RUNTIMES = (("GE-Proton", "GE-Proton"), ("Wine-GE", "Wine-GE"), ("custom", "custom"))
KNOWN_RUNTIMES = frozenset(value for _, value in RUNTIMES)
PREFERENCES_CSS = """
#preferences {
    width: 70%;
    max-width: 70;
    height: auto;
    border: round $accent;
    background: $surface;
    padding: 1 2;
}
#preferences Select, #preferences Input {
    margin-bottom: 1;
}
"""


class PreferencesScreen(ModalScreen[None]):
    CSS = PREFERENCES_CSS
    BINDINGS = [
        Binding("escape", "cancel", "Cancel", show=False),
        Binding("ctrl+s", "save", "Save", show=True),
    ]

    def compose(self) -> ComposeResult:
        config = getattr(self.app.application, "config", None)
        current = getattr(config, "compat_runtime", "GE-Proton") or "GE-Proton"
        path = getattr(config, "compat_runtime_path", "") or ""
        selected = current if current in KNOWN_RUNTIMES else "custom"
        with Vertical(id="preferences"):
            yield Static("[bold]Compatibility runtime[/]")
            yield Label("Runtime")
            yield Select(RUNTIMES, value=selected, allow_blank=False, id="runtime")
            yield Label("Runtime path (custom installs)")
            yield Input(value=path, placeholder="/path/to/runtime", id="runtime-path")
            with Vertical():
                yield Button("Save", id="save", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save":
            self.action_save()
        else:
            self.action_cancel()

    def select_runtime(self, name: str) -> None:
        """Set the selected runtime; used by keyboard tests and scripts."""
        self.query_one("#runtime", Select).value = name

    def action_save(self) -> None:
        runtime = self.query_one("#runtime", Select).value
        path = self.query_one("#runtime-path", Input).value.strip()
        self.app.run_command("set_compat_runtime", "Saving compatibility runtime", runtime, path)
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)
