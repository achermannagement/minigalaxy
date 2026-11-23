"""Frontend contract. Core code never imports a frontend implementation."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class Frontend(Protocol):
    def run(self) -> None:
        """Start the frontend main loop."""

    def close(self) -> None:
        """Stop the frontend main loop."""

    def show_error(self, message: str, detail: str = "") -> None:
        """Show an error to the user."""

    def ask_question(self, message: str) -> bool:
        """Ask a yes/no question."""

    def request_login(self, auth_url: str, redirect_url: str = "") -> str | None:
        """Perform the browser login flow and return the auth code."""

    def show_notification(self, message: str) -> None:
        """Show a non-blocking notification."""

    def open_url(self, url: str) -> None:
        """Open a URL with the system handler."""
