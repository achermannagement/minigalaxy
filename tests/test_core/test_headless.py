import subprocess
import sys
import unittest


BLOCKED_IMPORT_SCRIPT = """
import sys

class BlockUI:
    blocked = {"gi", "Gtk", "Adw", "WebKit", "textual"}

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in self.blocked:
            raise ImportError("blocked UI import: " + fullname)
        return None

sys.meta_path.insert(0, BlockUI())
import minigalaxy.core
bad = sorted({name.split(".")[0] for name in sys.modules
              if name.split(".")[0] in BlockUI.blocked})
assert not bad, "core imported UI modules: %r" % bad
print("headless core ok")
"""


class TestHeadlessImport(unittest.TestCase):
    def test_core_imports_without_ui_toolkit(self):
        result = subprocess.run(
            [sys.executable, "-c", BLOCKED_IMPORT_SCRIPT],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("headless core ok", result.stdout)

    def test_version_works_without_frontend(self):
        result = subprocess.run(
            [sys.executable, "-m", "minigalaxy", "--ui", "tui", "--version"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("2.0.0", result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
