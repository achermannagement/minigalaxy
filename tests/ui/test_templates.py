"""Validate every packaged UI template with the real Gtk.Builder."""

import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = sorted((ROOT / "minigalaxy" / "ui" / "data").glob("*.ui"))

VALIDATE = r"""
import sys
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw
Adw.init()
for path in sys.argv[1:]:
    builder = Gtk.Builder.new_from_file(path)
    if not builder.get_objects():
        raise RuntimeError("empty template: " + path)
"""


class TestTemplates(unittest.TestCase):
    def test_all_templates_load_with_gtk4_builder(self):
        self.assertTrue(TEMPLATES, "no UI templates found")
        system_python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else None
        if system_python is None:
            self.skipTest("system Python with GTK 4 typelibs is unavailable")
        result = subprocess.run(
            [system_python, "-c", VALIDATE, *(str(path) for path in TEMPLATES)],
            capture_output=True, text=True, timeout=45, check=False,
        )
        self.assertEqual(0, result.returncode, result.stderr)

    def test_no_legacy_gtk3_templates_remain(self):
        for template in TEMPLATES:
            with self.subTest(template=template.name):
                text = template.read_text(encoding="utf-8")
                self.assertNotIn("<template ", text)
                self.assertNotIn("gtk+", text)
                self.assertNotIn("Gtk.Dialog", text)

    def test_entrypoint_has_no_gtk3_imports(self):
        for module in (ROOT / "minigalaxy" / "ui").glob("*.py"):
            with self.subTest(module=module.name):
                text = module.read_text(encoding="utf-8")
                self.assertNotIn("WebKit2", text)
                self.assertNotIn("Gtk', '3.0", text)
                self.assertNotIn('Gtk", "3.0', text)
                self.assertNotIn("shell=True", text)


if __name__ == "__main__":
    unittest.main()
