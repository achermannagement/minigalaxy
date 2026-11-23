import sys
import types
import unittest
from unittest.mock import patch

from minigalaxy.core.frontend import Frontend


class CompleteFrontend:
    def run(self):
        pass

    def close(self):
        pass

    def show_error(self, message, detail=""):
        pass

    def ask_question(self, message):
        return True

    def request_login(self, auth_url, redirect_url=""):
        return "code"

    def show_notification(self, message):
        pass

    def open_url(self, url):
        pass


class IncompleteFrontend(CompleteFrontend):
    open_url = None


class TestFrontendProtocol(unittest.TestCase):
    def test_conforming_frontend_is_accepted(self):
        self.assertIsInstance(CompleteFrontend(), Frontend)

    def test_missing_method_is_rejected(self):
        self.assertNotIsInstance(IncompleteFrontend(), Frontend)

    def test_entry_point_selects_frontend_after_parsing(self):
        from minigalaxy.minigalaxy import cli_params, load_frontend

        args = cli_params(["--ui", "tui", "--dry-run"])
        self.assertEqual("tui", args.ui)
        self.assertTrue(args.dry_run)
        created = []

        class FakeFrontend(CompleteFrontend):
            def __init__(self, application):
                created.append(application)

        fake_module = types.SimpleNamespace(TuiFrontend=FakeFrontend)
        with patch.dict(sys.modules, {"minigalaxy.tui.app": fake_module}):
            frontend = load_frontend("tui", object())
        self.assertIsInstance(frontend, FakeFrontend)
        self.assertEqual(1, len(created))

    def test_auto_selection(self):
        from minigalaxy.minigalaxy import select_frontend_name

        with patch.dict("os.environ", {"DISPLAY": "", "WAYLAND_DISPLAY": ""}, clear=False):
            self.assertEqual("tui", select_frontend_name("auto"))
        with patch.dict("os.environ", {"WAYLAND_DISPLAY": "wayland-0"}, clear=False):
            self.assertEqual("gtk", select_frontend_name("auto"))
        self.assertEqual("tui", select_frontend_name("tui"))


if __name__ == "__main__":
    unittest.main()
