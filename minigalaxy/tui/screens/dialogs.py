"""Modal dialogs used by the Textual frontend."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Static

DIALOG_CSS = """
#dialog {
    width: 70%;
    max-width: 78;
    height: auto;
    border: round $accent;
    background: $surface;
    padding: 1 2;
}
#dialog Static {
    margin-bottom: 1;
}
#dialog Input {
    margin-bottom: 1;
}
#dialog Button {
    margin-right: 1;
}
"""


class ErrorScreen(ModalScreen[None]):
    CSS = DIALOG_CSS
    BINDINGS = [
        Binding("enter", "close", "Close", show=False),
        Binding("escape", "close", "Close", show=False),
    ]

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__()
        self.message = message
        self.detail = detail

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(f"[bold red]Error[/]: {self.message}")
            if self.detail:
                yield Static(self.detail)
            yield Static("Press Enter to continue")

    def action_close(self) -> None:
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    CSS = DIALOG_CSS
    BINDINGS = [
        Binding("y", "confirm", "Yes", show=False),
        Binding("enter", "confirm", "Yes", show=False),
        Binding("n", "decline", "No", show=False),
        Binding("escape", "decline", "No", show=False),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(self.message)
            yield Static("[bold]Y[/] yes   [bold]N[/] no")

    def action_confirm(self) -> None:
        self.dismiss(True)

    def action_decline(self) -> None:
        self.dismiss(False)


class LoginScreen(ModalScreen[str | None]):
    CSS = DIALOG_CSS
    BINDINGS = [Binding("escape", "cancel", "Cancel", show=False)]

    def __init__(self, auth_url: str, redirect_url: str = "") -> None:
        super().__init__()
        self.auth_url = auth_url
        self.redirect_url = redirect_url

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static("[bold]Log in to GOG[/]")
            yield Static(f"Open: {self.auth_url}")
            if self.redirect_url:
                yield Static(f"Redirect: {self.redirect_url}")
            yield Input(placeholder="Paste the authorization code", id="auth-code")
            with Horizontal():
                yield Button("Log in", id="submit", variant="primary")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#auth-code", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._submit(event.value)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "submit":
            self._submit(self.query_one("#auth-code", Input).value)
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _submit(self, value: str) -> None:
        code = value.strip()
        self.dismiss(code or None)
