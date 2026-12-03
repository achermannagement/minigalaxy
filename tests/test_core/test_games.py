import tempfile
import unittest
from pathlib import Path

from minigalaxy.core import games
from minigalaxy.file_info import FileInfo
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


if __name__ == "__main__":
    unittest.main()
