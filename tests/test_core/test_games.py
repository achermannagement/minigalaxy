import tempfile
import unittest
from pathlib import Path
from unittest import mock

from minigalaxy.api import ApiUnavailable
from minigalaxy.core import EventBus, games
from minigalaxy.core.events import Error
from minigalaxy.core.games import GameService
from minigalaxy.core.store import ApplicationStore
from minigalaxy.file_info import FileInfo
from minigalaxy.game import Game
from minigalaxy.installer.inventory import InstallerInventory


class KeptInstallerSelectionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def _write_installer(self, name):
        path = self.root / name
        path.write_bytes(b"installer")
        inventory = InstallerInventory(str(path))
        inventory.add_file(str(path), FileInfo(size=path.stat().st_size))
        inventory.save()
        return path

    def test_linux_installers_are_never_offered(self):
        self._write_installer("setup_game.sh")
        self.assertIsNone(games._complete_kept_inventory(self.root))

    def test_windows_installers_are_offered(self):
        path = self._write_installer("setup_game.exe")
        inventory = games._complete_kept_inventory(self.root)
        self.assertIsNotNone(inventory)
        self.assertEqual(str(path), inventory.installer_executable)


class OfflineDownloadTest(unittest.TestCase):
    def setUp(self):
        self.bus = EventBus()
        self.addCleanup(self.bus.close)
        self.errors = []
        self.bus.subscribe(Error, self.errors.append)
        self.store = ApplicationStore()
        self.store.set_games([Game(name="Alpha", game_id=1), Game(name="Beta", game_id=2)])
        self.api = mock.MagicMock()
        self.api.get_download_info.side_effect = ApiUnavailable("GOG is not reachable")
        self.config = mock.MagicMock()
        self.config.current_downloads = [1, 2]
        self.service = GameService(
            self.config, self.api, mock.MagicMock(), self.bus, self.store,
        )

    def _reported_errors(self):
        self.bus.wait_for_idle(timeout=5)
        return self.errors

    def test_unreachable_api_reports_a_plain_message(self):
        self.assertFalse(self.service.download_game(1))

        errors = self._reported_errors()
        self.assertEqual(1, len(errors))
        self.assertEqual("Download error", errors[0].message)
        self.assertEqual("GOG is not reachable", errors[0].detail)
        self.assertEqual(1, errors[0].game_id)

    def test_resume_stops_once_the_api_is_offline(self):
        self.api.is_offline.side_effect = [False, True]

        self.service.resume_expected_downloads()

        self.assertEqual(1, self.api.get_download_info.call_count)
        self.assertEqual(1, len(self._reported_errors()))


if __name__ == "__main__":
    unittest.main()
