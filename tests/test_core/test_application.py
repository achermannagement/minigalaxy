import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from minigalaxy import Platform
from minigalaxy.core import EventBus, MinigalaxyApplication
from minigalaxy.core.events import (
    DownloadProgress, Error, GameStateChanged, InstallProgress,
    LibraryUpdated, LoginCompleted, LoginRequired, MigrationFinished,
)
from minigalaxy.core.presentation import AuthStatus
from minigalaxy.core.state import State
from minigalaxy.file_info import FileInfo
from minigalaxy.game import Game
from minigalaxy.installer.inventory import InstallerInventory
from minigalaxy.installer.model import InstallResult, InstallResultType


class FakeConfig:
    def __init__(self, root):
        self.install_dir = str(root / "games")
        self.lang = "en"
        self.locale = ""
        self.username = ""
        self.refresh_token = ""
        self.stay_logged_in = True
        self.keep_installers = False
        self.installed_filter = False
        self.compat_runtime = ""
        self.compat_runtime_path = ""
        self.current_downloads = []
        self.paused_downloads = {}
        self.events = []

    def start_batch_edit(self):
        self.events.append("batch-start")

    def save(self):
        self.events.append("save")

    def add_ongoing_download(self, game_id):
        if game_id not in self.current_downloads:
            self.current_downloads.append(game_id)

    def remove_ongoing_download(self, game_id):
        if game_id in self.current_downloads:
            self.current_downloads.remove(game_id)


class FakeApi:
    def __init__(self):
        self.game = Game("Alpha", game_id=1, url="https://gog.test/alpha")
        # A real GOG installer entry can list several files; large games ship as
        # multiple parts and every one of them becomes its own Download.
        self.files = [{"downlink": "https://gog.test/Alpha.exe"}]

    def check_connectivity(self):
        return True

    def authenticate(self, login_code=None, refresh_token=None):
        return "new-token"

    def get_login_url(self):
        return "https://auth.example/login"

    def get_redirect_url(self):
        return "https://auth.example/callback"

    def get_user_info(self):
        return "tester"

    def get_owned_products_ids(self):
        return []

    def get_library_page(self, page):
        return [self.game], "", True

    def get_info(self, game):
        return {"expanded_dlcs": [], "downloads": {"installers": []}}

    def get_version(self, game, dlc_title="", gameinfo=None):
        return "1.0"

    def get_download_info(self, game, dlc_title="", lang=""):
        return {
            "name": "Alpha installer", "os": "windows",
            "files": list(self.files),
        }

    def get_real_download_link(self, link):
        return "https://gog.test/" + link.rsplit("/", 1)[-1]

    def get_download_file_info(self, link):
        return FileInfo(md5="", size=100)


class FakeDownloadManager:
    def __init__(self, auto_finish=False):
        self.auto_finish = auto_finish
        self.downloaded = []
        self.canceled = []
        self.shutdown_calls = 0

    def download(self, downloads):
        self.downloaded.extend(downloads)
        if self.auto_finish:
            for download in downloads:
                download.finish()

    def finish_one(self, index=0):
        self.downloaded[index].finish()

    def fail_one(self, index=0, error="connection reset"):
        download = self.downloaded[index]
        download.error = error
        download.cancel()

    def cancel_download(self, downloads, *args, **kwargs):
        self.canceled.extend(downloads)

    def shutdown(self):
        self.shutdown_calls += 1


class FakeFrontend:
    def __init__(self, answer=True):
        self.answer = answer
        self.notifications = []
        self.errors = []

    def run(self):
        pass

    def close(self):
        pass

    def show_error(self, message, detail=""):
        self.errors.append(message)

    def ask_question(self, message):
        return self.answer

    def request_login(self, auth_url, redirect_url=""):
        return "auth-code"

    def show_notification(self, message):
        self.notifications.append(message)

    def open_url(self, url):
        pass


class FakeCompatibility:
    def __init__(self, config=None):
        self.installed = []
        self.launched = []
        self.uninstalled = []

    def install(self, game, installer_inventory=None, result_callback=None, config=None):
        self.installed.append(game.id)
        result_callback(InstallResult(game.id, InstallResultType.SUCCESS, "done"))

    def uninstall(self, game):
        self.uninstalled.append(game.id)
        return "ok"

    def get_launch_commands(self, game):
        return ["launch-command"]

    def launch(self, game, execute_command):
        self.launched.append((game.id, execute_command))
        return ""

    def set_runtime(self, name, path=""):
        self.runtime = (name, path)


class TestApplicationCommands(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "games").mkdir()
        self.config = FakeConfig(self.root)
        self.api = FakeApi()
        self.downloads = FakeDownloadManager(auto_finish=True)
        self.frontend = FakeFrontend()
        self.compat = FakeCompatibility()
        self.bus = EventBus()
        self.events = []
        state_dir = self.root / "state"
        state_dir.mkdir()
        self.api.game.status_file_path = str(state_dir / "alpha.json")
        for event_type in (LoginCompleted, LibraryUpdated, GameStateChanged,
                           DownloadProgress, InstallProgress, Error, MigrationFinished):
            self.bus.subscribe(event_type, self.events.append)
        self.app = MinigalaxyApplication(
            self.config, self.api, self.downloads, self.bus,
            frontend=self.frontend, compatibility=self.compat,
        )

    def tearDown(self):
        self.app.shutdown()
        self.bus.close()
        self.temp.cleanup()

    def _wait_for_events(self):
        self.bus.wait_for_idle(timeout=10)
        return [type(event) for event in self.events]

    def test_start_authenticates_and_loads_library(self):
        self.assertTrue(self.app.start().result(timeout=5))
        snapshot = self.app.snapshot()
        self.assertEqual(AuthStatus.SIGNED_IN, snapshot.auth.status)
        self.assertEqual("tester", snapshot.auth.username)
        self.assertEqual("new-token", self.config.refresh_token)
        self.assertEqual(1, len(snapshot.games))
        self.assertIn(LoginCompleted, self._wait_for_events())
        self.assertIn(LibraryUpdated, self._wait_for_events())

    def test_login_prompts_once_and_submits_code_once(self):
        self.config.stay_logged_in = False
        login_required = []
        self.bus.subscribe(LoginRequired, login_required.append)
        with patch.object(self.frontend, "request_login", return_value="auth-code") as prompt, \
                patch.object(self.api, "authenticate", wraps=self.api.authenticate) as authenticate:
            self.assertTrue(self.app.login().result(timeout=5))
        prompt.assert_called_once()
        authenticate.assert_called_once()
        self.assertEqual("auth-code", authenticate.call_args.kwargs.get("login_code"))
        self.bus.wait_for_idle()
        self.assertEqual(1, len(login_required))

    def test_kept_installers_mark_games_installable(self):
        with patch.object(self.app.games, "_find_kept_inventory", return_value=object()):
            self.app.library.refresh()
        view = next(view for view in self.app.snapshot().games if view.game_id == 1)
        self.assertEqual(State.INSTALLABLE, view.state)
        self.assertTrue(view.installable)

    def test_shutdown_uses_live_install_queue(self):
        from minigalaxy.installer import core as installer_core

        queue = MagicMock()
        queue.shutdown.return_value = types.SimpleNamespace(title="Alpha")
        queue.worker = None
        with patch.object(installer_core, "INSTALL_QUEUE", queue):
            self.app.shutdown()
        queue.shutdown.assert_called_once()
        self.assertTrue(any("Alpha" in message for message in self.frontend.notifications))

    def test_download_install_and_launch_game(self):
        self.app.library.refresh()
        future = self.app.download_game(1)
        self.assertTrue(future.result(timeout=5))
        view = next(v for v in self.app.snapshot().games if v.game_id == 1)
        self.assertEqual(State.INSTALLED, view.state)
        self.assertEqual([1], self.compat.installed)
        self.assertEqual([], self.config.current_downloads)
        self.assertTrue(self.app.launch_game(1).result(timeout=5))
        self.assertEqual([(1, "launch-command")], self.compat.launched)
        self._wait_for_events()
        self.assertIn(InstallProgress, [type(e) for e in self.events])

    def _windows_inventory(self):
        inventory = InstallerInventory()
        inventory.item_id = 1
        inventory.target_platform = Platform.WINDOWS
        inventory.installer_executable = str(self.root / "setup_alpha.exe")
        return inventory

    def test_install_clears_stale_native_linux_flag(self):
        self.app.library.refresh()
        game = self.api.game
        Path(game.status_file_path).write_text(json.dumps({"compat": "unsupported"}), encoding="utf-8")

        self.assertTrue(self.app.games.install_game(1, self._windows_inventory()))

        self.assertEqual([1], self.compat.installed)
        self.assertNotIn("compat", json.loads(Path(game.status_file_path).read_text(encoding="utf-8")))
        self.assertEqual(str(self.root / "games" / "Alpha"), game.install_dir)
        view = next(v for v in self.app.snapshot().games if v.game_id == 1)
        self.assertEqual(State.INSTALLED, view.state)

    def test_install_refuses_non_windows_inventory(self):
        self.app.library.refresh()
        inventory = self._windows_inventory()
        inventory.target_platform = Platform.LINUX
        inventory.installer_executable = str(self.root / "setup_alpha.sh")

        self.assertFalse(self.app.games.install_game(1, inventory))

        self.assertEqual([], self.compat.installed)
        view = next(v for v in self.app.snapshot().games if v.game_id == 1)
        self.assertEqual(State.DOWNLOADABLE, view.state)

    def test_cancel_download_restores_state(self):
        self.downloads.auto_finish = False
        self.app.library.refresh()
        self.assertTrue(self.app.download_game(1).result(timeout=5))
        self.assertEqual(1, len(self.downloads.downloaded))
        self.assertTrue(self.app.cancel_download(1).result(timeout=5))
        self.assertEqual(1, len(self.downloads.canceled))
        view = next(v for v in self.app.snapshot().games if v.game_id == 1)
        self.assertEqual(State.DOWNLOADABLE, view.state)
        self.assertEqual([], self.config.current_downloads)

    def _use_multipart_installer(self):
        # GOG ships large games as setup.exe plus numbered .bin parts
        self.api.files = [
            {"downlink": "https://gog.test/Alpha.exe"},
            {"downlink": "https://gog.test/Alpha-1.bin"},
        ]

    def test_multipart_download_leaves_no_rows(self):
        """Every part's row must go away, not just the last one's.

        Only the last finisher used to be deregistered, so a two-part installer
        left a row at 100% forever, pinning the UI on the downloads page.
        """
        self._use_multipart_installer()
        self.downloads.auto_finish = False
        self.app.library.refresh()
        self.assertTrue(self.app.download_game(1).result(timeout=5))
        self.assertEqual(2, len(self.downloads.downloaded))
        self.assertEqual(2, len(self.app.snapshot().downloads))

        self.downloads.finish_one(0)
        self.assertEqual(1, len(self.app.snapshot().downloads), "finished part still listed")

        self.downloads.finish_one(1)
        self.assertEqual((), self.app.snapshot().downloads)
        view = next(v for v in self.app.snapshot().games if v.game_id == 1)
        self.assertEqual(State.INSTALLED, view.state)
        self.assertEqual([1], self.compat.installed)
        self.assertEqual([], self.config.current_downloads)

    def test_failed_part_cancels_siblings_and_restores_state(self):
        self._use_multipart_installer()
        self.downloads.auto_finish = False
        self.app.library.refresh()
        self.assertTrue(self.app.download_game(1).result(timeout=5))

        self.downloads.finish_one(0)
        self.downloads.fail_one(1)

        self.assertEqual((), self.app.snapshot().downloads)
        view = next(v for v in self.app.snapshot().games if v.game_id == 1)
        self.assertEqual(State.DOWNLOADABLE, view.state)
        self.assertEqual([], self.config.current_downloads)
        errors = [event for event in self._wait_for_events() if event is Error]
        self.assertEqual(1, len(errors))

    def test_download_rows_cannot_outlive_tracking(self):
        """Snapshot rows are derived, so a dropped download can never strand a row."""
        self.downloads.auto_finish = False
        self.app.library.refresh()
        self.assertTrue(self.app.download_game(1).result(timeout=5))
        self.assertEqual(1, len(self.app.snapshot().downloads))

        self.app.games._downloads.clear()
        self.assertEqual((), self.app.snapshot().downloads)

    def test_cancel_download_clears_row_and_restores_state(self):
        self.downloads.auto_finish = False
        self.app.library.refresh()
        self.assertTrue(self.app.download_game(1).result(timeout=5))
        self.assertEqual(1, len(self.app.snapshot().downloads))

        self.assertTrue(self.app.cancel_download(1).result(timeout=5))
        self.assertEqual((), self.app.snapshot().downloads)
        view = next(v for v in self.app.snapshot().games if v.game_id == 1)
        self.assertEqual(State.DOWNLOADABLE, view.state)

    def test_cancel_download_without_downloads_is_a_noop(self):
        self.app.library.refresh()
        self.assertFalse(self.app.cancel_download(1).result(timeout=5))

    def test_uninstall_and_compat_runtime(self):
        self.app.library.refresh()
        self.assertTrue(self.app.uninstall_game(1).result(timeout=5))
        self.assertEqual([1], self.compat.uninstalled)
        self.app.set_compat_runtime("umu", "/tmp/umu").result(timeout=5)
        self.assertEqual("umu", self.config.compat_runtime)
        self.assertEqual(("umu", "/tmp/umu"), self.compat.runtime)

    def test_filters_flow_through_store(self):
        self.app.library.refresh()
        self.app.set_filters(search="alp", installed_only=True).result(timeout=5)
        self.assertEqual("alp", self.app.snapshot().filters.search)
        self.assertTrue(self.app.snapshot().filters.installed_only)

    def test_logout_clears_credentials(self):
        self.config.refresh_token = "token"
        self.config.username = "tester"
        self.app.logout().result(timeout=5)
        self.assertEqual("", self.config.refresh_token)
        self.assertEqual("", self.config.username)

    def test_migrate_publishes_finished_event(self):
        report = types.SimpleNamespace(render=lambda: "migration complete")
        with patch("minigalaxy.migration.migrate", return_value=report) as migrate:
            result = self.app.migrate(dry_run=True).result(timeout=5)
        self.assertTrue(migrate.called)
        self.assertTrue(migrate.call_args.kwargs["dry_run"])
        self.assertIs(report, result)
        self.assertIn(MigrationFinished, self._wait_for_events())
        self.assertIn("migration complete", self.frontend.notifications)

    def test_shutdown_is_idempotent(self):
        self.app.shutdown()
        self.app.shutdown()
        self.assertEqual(1, self.downloads.shutdown_calls)


if __name__ == "__main__":
    unittest.main()
