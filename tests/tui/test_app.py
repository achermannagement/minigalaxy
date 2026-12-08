"""Deterministic tests for the Textual frontend using a fake core application."""

from __future__ import annotations

import threading
import unittest
from concurrent.futures import Future
from unittest import mock

from minigalaxy.core.events import (
    DownloadProgress,
    Error,
    EventBus,
    GameStateChanged,
    InstallProgress,
    LibraryUpdated,
)
from minigalaxy.core.presentation import AuthInfo, AuthStatus, GameView, StoreSnapshot
from minigalaxy.entity.state import State
from minigalaxy.tui import TuiFrontend
from minigalaxy.tui.screens.dialogs import ConfirmScreen, ErrorScreen, LoginScreen
from minigalaxy.tui.screens.game_options import GameOptionsScreen
from minigalaxy.tui.screens.preferences import PreferencesScreen
from minigalaxy.tui.widgets.game_list import GameListView
from minigalaxy.tui.widgets.progress import ProgressView
from textual.widgets import Checkbox, Input


class FakeConfig:
    def __init__(self) -> None:
        self.compat_runtime = "GE-Proton"
        self.compat_runtime_path = ""


class FakeRuntime:
    def __init__(self, key: str, name: str, path: str = "") -> None:
        self.key = key
        self.name = name
        self.path = path


class FakeCoreApplication:
    def __init__(self) -> None:
        self.events = EventBus()
        self.config = FakeConfig()
        self.commands: list[tuple] = []
        self.game_runtimes: dict[int, tuple[str, str]] = {}
        self.game_bypass: dict[int, bool] = {}
        self.game_env: dict[int, str] = {}
        self.compatibility = mock.MagicMock()
        self.compatibility.runtime_choices.return_value = [
            FakeRuntime("GE-Proton", "GE-Proton (latest)", "GE-Proton"),
            FakeRuntime("custom", "GE-Proton10-34", "/builds/GE-Proton10-34"),
            FakeRuntime("custom", "Custom path", ""),
        ]
        self.games = {
            1: GameView(game_id=1, name="Hollow Knight", state=State.INSTALLED, installed=True),
            2: GameView(game_id=2, name="Stardew Valley", state=State.DOWNLOADABLE),
        }

    def snapshot(self) -> StoreSnapshot:
        return StoreSnapshot(
            games=tuple(self.games.values()),
            auth=AuthInfo(AuthStatus.SIGNED_IN, "tester"),
        )

    def _record(self, name: str, *args) -> Future:
        self.commands.append((name,) + args)
        future: Future = Future()
        future.set_result(None)
        return future

    def refresh_library(self):
        return self._record("refresh_library")

    def login(self, code=None):
        return self._record("login", code)

    def logout(self):
        return self._record("logout")

    def download_game(self, game_id: int):
        return self._record("download_game", game_id)

    def cancel_download(self, game_id: int, download_id: str = ""):
        return self._record("cancel_download", game_id, download_id)

    def install_game(self, game_id: int):
        return self._record("install_game", game_id)

    def update_game(self, game_id: int):
        return self._record("update_game", game_id)

    def uninstall_game(self, game_id: int):
        return self._record("uninstall_game", game_id)

    def launch_game(self, game_id: int):
        return self._record("launch_game", game_id)

    def set_compat_runtime(self, name: str, path: str = ""):
        self.config.compat_runtime = name
        if path:
            self.config.compat_runtime_path = path
        return self._record("set_compat_runtime", name, path)

    def game_compat_runtime(self, game_id: int) -> tuple[str, str]:
        return self.game_runtimes.get(game_id, ("", ""))

    def set_game_compat_runtime(self, game_id: int, name: str, path: str = ""):
        self.game_runtimes[game_id] = (name, path)
        return self._record("set_game_compat_runtime", game_id, name, path)

    def game_wrapper_bypass(self, game_id: int) -> bool:
        return self.game_bypass.get(game_id, False)

    def set_game_wrapper_bypass(self, game_id: int, enabled: bool):
        self.game_bypass[game_id] = enabled
        return self._record("set_game_wrapper_bypass", game_id, enabled)

    def game_variables(self, game_id: int) -> str:
        return self.game_env.get(game_id, "")

    def set_game_variables(self, game_id: int, variables: str):
        self.game_env[game_id] = variables
        return self._record("set_game_variables", game_id, variables)


class TuiFrontendTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.core = FakeCoreApplication()
        self.frontend = TuiFrontend(application=self.core)

    def tearDown(self) -> None:
        self.core.events.close(drain=True)

    @staticmethod
    async def _settle(pilot, times: int = 4) -> None:
        for _ in range(times):
            await pilot.pause(0.05)

    async def test_startup_renders_snapshot(self) -> None:
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            games = self.frontend.screen.query_one(GameListView)
            status = str(self.frontend.screen.query_one("#status").content)
            self.assertEqual(str(games.get_cell("1", "name")), "Hollow Knight")
            self.assertEqual(str(games.get_cell("2", "name")), "Stardew Valley")
            self.assertIn("Signed In", status)
            self.assertIn("tester", status)
            self.assertIn("2 games", status)

    async def test_events_update_widgets(self) -> None:
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            self.core.events.publish(LibraryUpdated((1, 2)))
            self.core.events.publish(GameStateChanged(2, State.DOWNLOADING, 42))
            self.core.events.publish(DownloadProgress("download-1", 2, 65, "active"))
            self.core.events.publish(InstallProgress(2, 75, "install", "unpacking"))
            await self._settle(pilot, 6)

            games = self.frontend.screen.query_one(GameListView)
            activity = self.frontend.screen.query_one(ProgressView).query_one("#activity-detail")
            status = str(self.frontend.screen.query_one("#status").content)
            self.assertEqual(str(games.get_cell("2", "state")), "Downloading")
            self.assertEqual(str(games.get_cell("2", "progress")), "42%")
            self.assertIn("75%", str(activity.content))
            self.assertIn("unpacking", str(activity.content))
            self.assertIn("Game 2", status)

    async def test_error_event_shows_modal(self) -> None:
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            self.core.events.publish(Error("Download failed", "no space left"))
            await self._settle(pilot, 6)
            self.assertIsInstance(self.frontend.screen, ErrorScreen)
            await pilot.press("enter")
            await pilot.pause()
            self.assertNotIsInstance(self.frontend.screen, ErrorScreen)

    async def test_install_update_and_launch_commands_dispatch(self) -> None:
        async with self.frontend.run_test() as pilot:
            await pilot.pause()
            await pilot.press("i", "u", "d", "x", "c", "enter")
            await pilot.pause()
            self.assertEqual(
                self.core.commands,
                [
                    ("install_game", 1),
                    ("update_game", 1),
                    ("download_game", 1),
                    ("uninstall_game", 1),
                    ("cancel_download", 1, ""),
                    ("launch_game", 1),
                ],
            )

    async def test_login_modal_returns_code(self) -> None:
        result: dict[str, str | None] = {}

        def login() -> None:
            result["code"] = self.frontend.request_login(
                "https://auth.example/login", "https://auth.example/callback"
            )

        async with self.frontend.run_test() as pilot:
            await pilot.pause()
            with mock.patch.object(self.frontend, "open_url"):
                worker = threading.Thread(target=login, daemon=True)
                worker.start()
                await pilot.pause()
                self.assertIsInstance(self.frontend.screen, LoginScreen)
                await pilot.press(*"g0g-code")
                await pilot.press("enter")
                worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            self.assertEqual(result["code"], "g0g-code")

    async def test_login_before_run_uses_console_prompt(self) -> None:
        with mock.patch.object(self.frontend, "open_url"), mock.patch(
            "builtins.input", return_value="console-code"
        ):
            self.assertEqual(
                self.frontend.request_login("https://auth.example/login"), "console-code"
            )

    async def test_confirm_modal_answers_question(self) -> None:
        result: dict[str, bool] = {}

        def ask() -> None:
            result["answer"] = self.frontend.ask_question("Uninstall game?")

        async with self.frontend.run_test() as pilot:
            await pilot.pause()
            worker = threading.Thread(target=ask, daemon=True)
            worker.start()
            await pilot.pause()
            self.assertIsInstance(self.frontend.screen, ConfirmScreen)
            await pilot.press("y")
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            self.assertTrue(result["answer"])

    async def test_runtime_selection_writes_config(self) -> None:
        async with self.frontend.run_test() as pilot:
            await pilot.pause()
            await pilot.press("p")
            await pilot.pause()
            screen = self.frontend.screen
            self.assertIsInstance(screen, PreferencesScreen)
            screen.select_runtime("Wine-GE")
            await pilot.pause()
            await pilot.press("ctrl+s")
            await pilot.pause()
            self.assertEqual(self.core.config.compat_runtime, "Wine-GE")
            self.assertIn(("set_compat_runtime", "Wine-GE", ""), self.core.commands)

    async def test_per_game_runtime_is_saved(self) -> None:
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            await pilot.press("s")
            await self._settle(pilot)
            screen = self.frontend.screen
            self.assertIsInstance(screen, GameOptionsScreen)
            self.assertEqual("Hollow Knight", screen.game_name)

            screen.select_runtime(2)
            await self._settle(pilot)
            await pilot.press("ctrl+s")
            await self._settle(pilot)

        self.assertEqual(
            [
                ("set_game_compat_runtime", 1, "custom", "/builds/GE-Proton10-34"),
                ("set_game_wrapper_bypass", 1, False),
                ("set_game_variables", 1, ""),
            ],
            self.core.commands,
        )

    async def test_per_game_runtime_can_be_cleared(self) -> None:
        self.core.game_runtimes[1] = ("custom", "/builds/GE-Proton10-34")
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            await pilot.press("s")
            await self._settle(pilot)
            screen = self.frontend.screen
            screen.select_runtime(0)
            await self._settle(pilot)
            await pilot.press("ctrl+s")
            await self._settle(pilot)

        self.assertEqual(
            [
                ("set_game_compat_runtime", 1, "", ""),
                ("set_game_wrapper_bypass", 1, False),
                ("set_game_variables", 1, ""),
            ],
            self.core.commands,
        )

    async def test_dgvoodoo_bypass_is_saved(self) -> None:
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            await pilot.press("s")
            await self._settle(pilot)
            screen = self.frontend.screen
            screen.query_one("#bypass", Checkbox).value = True
            await self._settle(pilot)
            await pilot.press("ctrl+s")
            await self._settle(pilot)

        self.assertIn(("set_game_wrapper_bypass", 1, True), self.core.commands)
        self.assertTrue(self.core.game_bypass[1])

    async def test_dgvoodoo_bypass_is_preselected(self) -> None:
        self.core.game_bypass[1] = True
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            await pilot.press("s")
            await self._settle(pilot)
            screen = self.frontend.screen
            self.assertTrue(screen.query_one("#bypass", Checkbox).value)

    async def test_launch_variables_are_saved(self) -> None:
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            await pilot.press("s")
            await self._settle(pilot)
            screen = self.frontend.screen
            screen.query_one("#variables", Input).value = "__GL_ExtensionStringVersion=17700"
            await self._settle(pilot)
            await pilot.press("ctrl+s")
            await self._settle(pilot)

        self.assertIn(
            ("set_game_variables", 1, "__GL_ExtensionStringVersion=17700"), self.core.commands
        )
        self.assertEqual("__GL_ExtensionStringVersion=17700", self.core.game_env[1])

    async def test_launch_variables_are_preselected(self) -> None:
        self.core.game_env[1] = "FOO=1"
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            await pilot.press("s")
            await self._settle(pilot)
            screen = self.frontend.screen
            self.assertEqual("FOO=1", screen.query_one("#variables", Input).value)

    async def test_options_without_a_selected_game_only_notifies(self) -> None:
        async with self.frontend.run_test() as pilot:
            await self._settle(pilot)
            library = self.frontend.screen
            with mock.patch.object(library.game_list, "selected_game", return_value=None):
                await pilot.press("s")
                await self._settle(pilot)
            self.assertNotIsInstance(self.frontend.screen, GameOptionsScreen)

        self.assertEqual([], self.core.commands)


if __name__ == "__main__":
    unittest.main()
