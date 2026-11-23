import os
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from minigalaxy import paths, xdg


class TestXdgPaths(TestCase):

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.home = self.root / "home"
        self.env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.root / "xdg-config"),
            "XDG_DATA_HOME": str(self.root / "xdg-data"),
            "XDG_STATE_HOME": str(self.root / "xdg-state"),
            "XDG_CACHE_HOME": str(self.root / "xdg-cache"),
            "XDG_RUNTIME_DIR": str(self.root / "xdg-runtime"),
        }

    def test_app_id_and_paths(self):
        self.assertEqual("io.github.sharkwouter.Minigalaxy", xdg.APP_ID)
        self.assertEqual(Path(self.env["XDG_CONFIG_HOME"]), xdg.config_home(self.env))
        self.assertEqual(Path(self.env["XDG_DATA_HOME"]), xdg.data_home(self.env))
        self.assertEqual(Path(self.env["XDG_STATE_HOME"]), xdg.state_home(self.env))
        self.assertEqual(Path(self.env["XDG_CACHE_HOME"]), xdg.cache_home(self.env))
        self.assertEqual(Path(self.env["XDG_RUNTIME_DIR"]), xdg.runtime_home(self.env))
        self.assertEqual(xdg.config_home(self.env) / xdg.APP_ID, xdg.config_dir(self.env))
        self.assertEqual(xdg.data_home(self.env) / xdg.APP_ID, xdg.data_dir(self.env))
        self.assertEqual(xdg.state_home(self.env) / xdg.APP_ID, xdg.state_dir(self.env))
        self.assertEqual(xdg.cache_home(self.env) / xdg.APP_ID, xdg.cache_dir(self.env))
        self.assertEqual(xdg.runtime_home(self.env) / xdg.APP_ID, xdg.runtime_dir(self.env))
        self.assertEqual(xdg.data_home(self.env) / "applications", xdg.applications_dir(self.env))
        self.assertEqual(xdg.data_dir(self.env) / "games", xdg.default_install_dir(self.env))
        self.assertEqual(xdg.data_dir(self.env) / "downloads", xdg.download_dir(self.env))
        self.assertEqual(xdg.data_dir(self.env) / "prefixes", xdg.prefixes_dir(self.env))
        self.assertEqual(xdg.state_dir(self.env) / "log/minigalaxy.log", xdg.log_file(self.env))
        self.assertEqual(xdg.state_dir(self.env) / "games", xdg.game_state_dir(self.env))
        self.assertEqual(xdg.state_dir(self.env) / "library.json", xdg.categories_file(self.env))

    def test_freedesktop_fallbacks(self):
        env = {"HOME": str(self.home)}
        self.assertEqual(self.home / ".config", xdg.config_home(env))
        self.assertEqual(self.home / ".local/share", xdg.data_home(env))
        self.assertEqual(self.home / ".local/state", xdg.state_home(env))
        self.assertEqual(self.home / ".cache", xdg.cache_home(env))
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        self.assertEqual(Path(f"/run/user/{uid}"), xdg.runtime_home(env))

    def test_relative_xdg_values_are_ignored(self):
        env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": "relative/config",
            "XDG_DATA_HOME": "relative/data",
            "XDG_STATE_HOME": "relative/state",
            "XDG_CACHE_HOME": "relative/cache",
            "XDG_RUNTIME_DIR": "relative/runtime",
        }
        self.assertEqual(self.home / ".config", xdg.config_home(env))
        self.assertEqual(self.home / ".local/share", xdg.data_home(env))
        self.assertEqual(self.home / ".local/state", xdg.state_home(env))
        self.assertEqual(self.home / ".cache", xdg.cache_home(env))
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        self.assertEqual(Path(f"/run/user/{uid}"), xdg.runtime_home(env))

    def test_injected_env_does_not_read_os_environ(self):
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "ambient")}):
            self.assertEqual(self.home / ".config", xdg.config_home({"HOME": str(self.home)}))
            self.assertEqual(Path(os.environ["XDG_CONFIG_HOME"]), xdg.config_home())

    def test_download_override_only_affects_downloads(self):
        override = str(self.root / "custom-downloads")
        env = dict(self.env, MINIGALAXY_DOWNLOAD_DIR=override)
        self.assertEqual(Path(override), xdg.download_dir(env))
        self.assertEqual(Path(self.env["XDG_CACHE_HOME"]) / xdg.APP_ID, xdg.cache_dir(env))
        self.assertEqual(xdg.data_dir(env) / "games", xdg.default_install_dir(env))

    def test_paths_do_not_create_directories(self):
        getters = (xdg.config_dir, xdg.data_dir, xdg.state_dir, xdg.cache_dir, xdg.runtime_dir,
                   xdg.applications_dir, xdg.default_install_dir, xdg.download_dir, xdg.prefixes_dir,
                   xdg.log_file, xdg.game_state_dir, xdg.categories_file)
        for getter in getters:
            getter(self.env)
        self.assertFalse(any(Path(path).exists() for path in self.env.values()))

    def test_legacy_path_constants_are_strings_from_xdg(self):
        expected = {
            "CONFIG_DIR": str(xdg.config_dir()),
            "CONFIG_FILE_PATH": str(xdg.config_dir() / "config.json"),
            "CONFIG_GAMES_DIR": str(xdg.game_state_dir()),
            "CACHE_DIR": str(xdg.cache_dir()),
            "DOWNLOAD_DIR": str(xdg.download_dir()),
            "LOG_DIR": str(xdg.log_file().parent),
            "LOG_FILE_PATH": str(xdg.log_file()),
            "THUMBNAIL_DIR": str(xdg.cache_dir() / "thumbnails"),
            "COVER_DIR": str(xdg.cache_dir() / "covers"),
            "ICON_DIR": str(xdg.cache_dir() / "icons"),
            "CATEGORIES_FILE_PATH": str(xdg.categories_file()),
            "APPLICATIONS_DIR": str(xdg.applications_dir()),
            "DEFAULT_INSTALL_DIR": str(xdg.default_install_dir()),
        }
        for name, value in expected.items():
            constant = getattr(paths, name)
            self.assertIsInstance(constant, str, name)
            self.assertEqual(value, constant, name)
