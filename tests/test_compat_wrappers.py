import tempfile
import unittest
from pathlib import Path

from minigalaxy.compat import wrappers

MARKER = "dgVoodoo".encode("utf-16-le")


class WrapperDetectionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def _write(self, name, marker=True, payload=b""):
        path = self.root / name
        path.write_bytes((MARKER if marker else b"") + b"stub" + payload)
        return path

    def test_dgvoodoo_dlls_are_recognised_by_their_version_resource(self):
        self.assertTrue(wrappers.is_dgvoodoo_dll(self._write("ddraw.dll")))

    def test_unrelated_dlls_are_not_recognised(self):
        self.assertFalse(wrappers.is_dgvoodoo_dll(self._write("d3drm.dll", marker=False)))

    def test_unreadable_file_is_not_recognised(self):
        self.assertFalse(wrappers.is_dgvoodoo_dll(self.root / "missing.dll"))

    def test_scan_finds_both_dgvoodoo_wrappers(self):
        self._write("ddraw.dll")
        self._write("D3DImm.dll")
        found = {path.name for path in wrappers.find_dgvoodoo_dlls(self.root)}
        self.assertEqual({"ddraw.dll", "D3DImm.dll"}, found)

    def test_scan_ignores_microsoft_d3drm(self):
        # Same file name dgVoodoo uses, but Microsoft's redistributable: must stay put.
        self._write("d3drm.dll", marker=False)
        self.assertEqual([], wrappers.find_dgvoodoo_dlls(self.root))

    def test_scan_ignores_non_wrapper_names(self):
        self._write("dofix.dll")
        self._write("game.exe")
        self.assertEqual([], wrappers.find_dgvoodoo_dlls(self.root))

    def test_scan_ignores_directories(self):
        (self.root / "ddraw.dll").mkdir()
        self.assertEqual([], wrappers.find_dgvoodoo_dlls(self.root))

    def test_scan_of_a_missing_directory_is_empty(self):
        self.assertEqual([], wrappers.find_dgvoodoo_dlls(self.root / "nope"))


class ApplyBypassTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.parked = wrappers.park_dir(self.root)
        for name in ("ddraw.dll", "D3DImm.dll"):
            (self.root / name).write_bytes(MARKER + b"stub")
        (self.root / "d3drm.dll").write_bytes(b"microsoft")
        (self.root / "DarkOmen.exe").write_bytes(b"exe")

    def test_enabling_moves_only_the_dgvoodoo_wrappers(self):
        moved, restored = wrappers.apply_bypass(self.root, True)

        self.assertEqual([], restored)
        self.assertEqual({"ddraw.dll", "D3DImm.dll"}, set(moved))
        self.assertTrue((self.parked / "ddraw.dll").is_file())
        self.assertTrue((self.parked / "D3DImm.dll").is_file())
        self.assertFalse((self.root / "ddraw.dll").exists())
        # The game executable and Microsoft's d3drm must survive untouched.
        self.assertTrue((self.root / "d3drm.dll").is_file())
        self.assertTrue((self.root / "DarkOmen.exe").is_file())

    def test_enabling_twice_is_a_no_op(self):
        wrappers.apply_bypass(self.root, True)
        moved, restored = wrappers.apply_bypass(self.root, True)
        self.assertEqual([], moved)
        self.assertEqual([], restored)

    def test_disabling_restores_the_wrappers(self):
        wrappers.apply_bypass(self.root, True)
        moved, restored = wrappers.apply_bypass(self.root, False)

        self.assertEqual([], moved)
        self.assertEqual({"ddraw.dll", "D3DImm.dll"}, set(restored))
        self.assertTrue((self.root / "ddraw.dll").is_file())
        self.assertFalse((self.parked / "ddraw.dll").exists())

    def test_disabling_twice_is_a_no_op(self):
        self.assertEqual(([], []), wrappers.apply_bypass(self.root, False))

    def test_reinstalled_wrapper_is_not_overwritten(self):
        wrappers.apply_bypass(self.root, True)
        reinstalled = self.root / "ddraw.dll"
        reinstalled.write_bytes(MARKER + b"newer")

        _moved, restored = wrappers.apply_bypass(self.root, False)

        self.assertEqual(["D3DImm.dll"], restored)
        self.assertEqual(MARKER + b"newer", reinstalled.read_bytes())
        # The parked copy is kept rather than deleted.
        self.assertTrue((self.parked / "ddraw.dll").is_file())

    def test_a_reinstalled_wrapper_is_parked_again_on_the_next_launch(self):
        wrappers.apply_bypass(self.root, True)
        (self.root / "ddraw.dll").write_bytes(MARKER + b"newer")

        moved, _restored = wrappers.apply_bypass(self.root, True)

        self.assertEqual(["ddraw.dll"], moved)
        self.assertEqual(MARKER + b"newer", (self.parked / "ddraw.dll").read_bytes())

    def test_missing_directory_is_a_no_op(self):
        self.assertEqual(([], []), wrappers.apply_bypass(self.root / "nope", True))


if __name__ == "__main__":
    unittest.main()
