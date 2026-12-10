import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from minigalaxy import migration, xdg


def _snapshot(root: Path) -> dict:
    return {str(path.relative_to(root)): path.read_bytes()
            for path in root.rglob("*") if path.is_file()}


class TestMigration(TestCase):

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.legacy = self.root / "config" / "minigalaxy"
        self.cache = self.root / "cache" / "minigalaxy"
        self.installs = self.root / "GOG Games"
        self.target = self.root / "new-layout"

    def _create_legacy_data(self):
        (self.legacy / "games").mkdir(parents=True)
        (self.legacy / "config.json").write_text(json.dumps({
            "install_dir": str(self.installs),
            "platform_mode": "linux",
            "show_windows_games": True,
            "wine_path": "/legacy/wine",
            "username": "legacy-user",
            "refresh_token": "legacy-token",
            "keep_installers": True,
            "future_setting": "keep-me",
        }), encoding="utf-8")
        (self.legacy / "games" / "My Game.json").write_text(json.dumps({
            "version": "1.0",
            "custom_wine": "/legacy/wine",
        }), encoding="utf-8")
        (self.legacy / "games" / "Native Game.json").write_text(json.dumps({
            "version": "2.0",
        }), encoding="utf-8")
        (self.legacy / "games" / "Explicit Linux.json").write_text(json.dumps({
            "version": "3.0",
            "platform": "linux",
        }), encoding="utf-8")

        for name, game in (("thumbnails", "123"), ("covers", "123"), ("icons", "123")):
            directory = self.cache / name
            directory.mkdir(parents=True)
            (directory / f"{game}.jpg").write_bytes(b"artwork")
        (self.cache / "categories.json").write_text(json.dumps({"My Game": "Favorites"}), encoding="utf-8")
        (self.cache / "download").mkdir(parents=True)
        (self.cache / "download" / "setup.bin").write_bytes(b"installer")

        for game in ("My Game", "Native Game"):
            (self.installs / game).mkdir(parents=True)
        (self.installs / "My Game" / "unins000.exe").write_bytes(b"")
        (self.installs / "Native Game" / "start.sh").write_bytes(b"#!/bin/sh\n")

    def _target_files(self) -> dict:
        app = xdg.APP_ID
        return {
            "config": self.target / "config" / app / "config.json",
            "windows_state": self.target / "state" / app / "games" / "My Game.json",
            "native_state": self.target / "state" / app / "games" / "Native Game.json",
            "explicit_state": self.target / "state" / app / "games" / "Explicit Linux.json",
            "categories": self.target / "state" / app / "library.json",
            "thumbnail": self.target / "cache" / app / "thumbnails" / "123.jpg",
            "installer": self.target / "data" / app / "downloads" / "setup.bin",
        }

    def test_full_migration_and_source_files_unchanged(self):
        self._create_legacy_data()
        source_snapshot = _snapshot(self.root / "config")
        source_snapshot.update(_snapshot(self.cache))

        report = migration.migrate(self.legacy, self.target)

        self.assertEqual([], report.failed)
        self.assertTrue(report.copied)
        self.assertIn("Copied:", report.render())
        files = self._target_files()
        for path in files.values():
            self.assertTrue(path.is_file(), str(path))

        config = json.loads(files["config"].read_text(encoding="utf-8"))
        self.assertEqual(2, config["schema_version"])
        self.assertEqual("legacy-user", config["username"])
        self.assertEqual("legacy-token", config["refresh_token"])
        self.assertTrue(config["keep_installers"])
        self.assertEqual("keep-me", config["future_setting"])
        for dropped in ("platform_mode", "show_windows_games", "wine_path"):
            self.assertNotIn(dropped, config)

        windows = json.loads(files["windows_state"].read_text(encoding="utf-8"))
        self.assertEqual("1.0", windows["version"])
        self.assertNotIn("custom_wine", windows)
        self.assertNotIn("compat", windows)
        native = json.loads(files["native_state"].read_text(encoding="utf-8"))
        self.assertEqual("unsupported", native["compat"])
        explicit = json.loads(files["explicit_state"].read_text(encoding="utf-8"))
        self.assertEqual("unsupported", explicit["compat"])
        self.assertEqual(b'{"My Game": "Favorites"}', files["categories"].read_bytes())
        self.assertEqual(b"artwork", files["thumbnail"].read_bytes())
        self.assertEqual(b"installer", files["installer"].read_bytes())

        current = _snapshot(self.root / "config")
        current.update(_snapshot(self.cache))
        self.assertEqual(source_snapshot, current)

    def test_default_legacy_install_root_is_migrated(self):
        self._create_legacy_data()
        config = json.loads((self.legacy / "config.json").read_text(encoding="utf-8"))
        del config["install_dir"]
        (self.legacy / "config.json").write_text(json.dumps(config), encoding="utf-8")

        with patch.dict(os.environ, {"HOME": str(self.root)}):
            migration.migrate(self.legacy, self.target)

        migrated = json.loads(self._target_files()["config"].read_text(encoding="utf-8"))
        self.assertEqual(str(self.root / "GOG Games"), migrated["install_dir"])

    def test_repair_restores_install_dir_after_previous_migration(self):
        self._create_legacy_data()
        migration.migrate(self.legacy, self.target)
        config_file = self._target_files()["config"]
        config = json.loads(config_file.read_text(encoding="utf-8"))
        del config["install_dir"]
        config_file.write_text(json.dumps(config), encoding="utf-8")

        report = migration.migrate(self.legacy, self.target)

        migrated = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertEqual(str(self.installs), migrated["install_dir"])
        self.assertTrue(any("install_dir repair" in item for item in report.copied))

    def test_second_run_is_idempotent(self):
        self._create_legacy_data()
        migration.migrate(self.legacy, self.target)
        before = _snapshot(self.target)

        report = migration.migrate(self.legacy, self.target)

        self.assertTrue(any("Already migrated" in warning for warning in report.warnings))
        self.assertEqual([], report.copied)
        self.assertEqual(before, _snapshot(self.target))

    def test_artwork_is_copied_into_a_pre_existing_target_directory(self):
        self._create_legacy_data()
        target_thumbnails = self.target / "cache" / xdg.APP_ID / "thumbnails"
        target_thumbnails.mkdir(parents=True)

        report = migration.migrate(self.legacy, self.target)

        self.assertEqual(b"artwork", (target_thumbnails / "123.jpg").read_bytes())
        self.assertIn("cached thumbnails: 1 file(s)", "\n".join(report.copied))

    def test_second_run_restores_missing_artwork(self):
        self._create_legacy_data()
        migration.migrate(self.legacy, self.target)
        thumbnail = self._target_files()["thumbnail"]
        thumbnail.unlink()

        report = migration.migrate(self.legacy, self.target)

        self.assertEqual(b"artwork", thumbnail.read_bytes())
        self.assertTrue(any("cached thumbnails" in item for item in report.copied))

    def test_dry_run_writes_nothing(self):
        self._create_legacy_data()
        target = self.root / "dry-run-layout"

        report = migration.migrate(self.legacy, target, dry_run=True)

        self.assertTrue(report.dry_run)
        self.assertTrue(report.copied)
        self.assertEqual([], report.failed)
        self.assertFalse(target.exists())
        self.assertTrue(report.render().startswith("Migration dry run"))

    def test_missing_legacy_data(self):
        empty = self.root / "empty-legacy"
        empty.mkdir()
        target = self.root / "empty-target"

        report = migration.migrate(empty, target)

        self.assertEqual([], report.failed)
        self.assertTrue(report.skipped)
        self.assertTrue((target / "state" / xdg.APP_ID / migration.MARKER_NAME).is_file())
        self.assertEqual([], list(empty.iterdir()))

    def test_corrupt_legacy_config(self):
        (self.legacy / "games").mkdir(parents=True)
        bad_config = b'{ "username": "broken",'
        (self.legacy / "config.json").write_bytes(bad_config)
        (self.legacy / "games" / "Some Game.json").write_text('{"version": "1"}', encoding="utf-8")

        report = migration.migrate(self.legacy, self.target)

        self.assertTrue(report.failed)
        self.assertEqual(bad_config, (self.legacy / "config.json").read_bytes())
        config = json.loads(self._target_files()["config"].read_text(encoding="utf-8"))
        self.assertEqual(2, config["schema_version"])
        self.assertNotIn("username", config)
        self.assertTrue((self.target / "state" / xdg.APP_ID / "games" / "Some Game.json").is_file())

    def test_existing_target_config_values_are_not_overwritten(self):
        self._create_legacy_data()
        config_file = self._target_files()["config"]
        config_file.parent.mkdir(parents=True)
        config_file.write_text(json.dumps({"username": "current-user"}), encoding="utf-8")

        migration.migrate(self.legacy, self.target)

        config = json.loads(config_file.read_text(encoding="utf-8"))
        self.assertEqual("current-user", config["username"])
        self.assertEqual("legacy-token", config["refresh_token"])

    def test_custom_legacy_root_and_defaults(self):
        custom = self.root / "old-layout"
        (custom / "cache").mkdir(parents=True)
        (custom / "config.json").write_text('{"username": "custom"}', encoding="utf-8")
        (custom / "cache" / "categories.json").write_text('{}', encoding="utf-8")

        report = migration.migrate(custom, self.target)

        self.assertEqual([], report.failed)
        self.assertEqual("custom", json.loads(self._target_files()["config"].read_text(
            encoding="utf-8"))["username"])
        self.assertTrue(self._target_files()["categories"].is_file())
        with patch.dict(os.environ, {"HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / "xdg-config"),
                                     "XDG_CACHE_HOME": str(self.root / "xdg-cache")}, clear=True):
            self.assertEqual(self.root / "xdg-config" / "minigalaxy", migration._legacy_config_root(None))

    def _create_legacy_prefix(self, game: str = "My Game", recursive: bool = True) -> Path:
        """Recreate the prefix 1.x put inside an install directory."""
        prefix = self.installs / game / "prefix"
        documents = prefix / "drive_c" / "users" / "jachermann" / "Documents"
        documents.mkdir(parents=True)
        (documents / "save.dat").write_bytes(b"save")
        (prefix / "dosdevices").mkdir()
        (prefix / "system.reg").write_bytes(b"WINE REGISTRY")
        (prefix / "dosdevices" / "c:").symlink_to("../drive_c")
        if recursive:
            (prefix / "drive_c" / "game").symlink_to("../..")
        return prefix

    def test_recursive_legacy_prefix_link_is_removed(self):
        self._create_legacy_data()
        prefix = self._create_legacy_prefix()

        report = migration.migrate(self.legacy, self.target)

        self.assertFalse((prefix / "drive_c" / "game").is_symlink())
        self.assertTrue((prefix / "dosdevices" / "c:").is_symlink())
        self.assertEqual(b"WINE REGISTRY", (prefix / "system.reg").read_bytes())
        self.assertEqual(b"save", (prefix / "drive_c/users/jachermann/Documents/save.dat").read_bytes())
        self.assertEqual([], report.failed)
        self.assertEqual(["legacy prefix link prefix/drive_c/game"], report.removed)

    def test_recursive_legacy_prefix_link_is_removed_after_previous_migration(self):
        self._create_legacy_data()
        migration.migrate(self.legacy, self.target)
        prefix = self._create_legacy_prefix()

        report = migration.migrate(self.legacy, self.target)

        self.assertFalse((prefix / "drive_c" / "game").is_symlink())
        self.assertEqual(["legacy prefix link prefix/drive_c/game"], report.removed)

    def test_legacy_prefix_without_recursive_link_is_left_alone(self):
        self._create_legacy_data()
        prefix = self._create_legacy_prefix(recursive=False)

        report = migration.migrate(self.legacy, self.target)

        self.assertEqual([], report.removed)
        self.assertTrue((prefix / "dosdevices" / "c:").is_symlink())
        self.assertTrue(any("none recursive" in item for item in report.skipped))

    def test_legacy_prefix_links_outside_the_install_dir_are_kept(self):
        self._create_legacy_data()
        prefix = self._create_legacy_prefix()
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (prefix / "drive_c" / "shared").symlink_to(elsewhere)

        migration.migrate(self.legacy, self.target)

        self.assertTrue((prefix / "drive_c" / "shared").is_symlink())
        self.assertFalse((prefix / "drive_c" / "game").is_symlink())

    def test_legacy_prefix_drive_root_is_removed(self):
        self._create_legacy_data()
        prefix = self._create_legacy_prefix()
        (prefix / "dosdevices" / "z:").symlink_to("/")

        report = migration.migrate(self.legacy, self.target)

        self.assertFalse((prefix / "dosdevices" / "z:").is_symlink())
        self.assertEqual(["legacy prefix link prefix/dosdevices/z:",
                          "legacy prefix link prefix/drive_c/game"], report.removed)

    def test_legacy_prefix_link_to_a_parent_of_the_install_dir_is_removed(self):
        self._create_legacy_data()
        prefix = self._create_legacy_prefix()
        (prefix / "drive_c" / "games").symlink_to(self.installs)

        migration.migrate(self.legacy, self.target)

        self.assertFalse((prefix / "drive_c" / "games").is_symlink())
        self.assertTrue((prefix / "dosdevices" / "c:").is_symlink())

    def test_prefix_directory_without_wine_layout_is_not_touched(self):
        self._create_legacy_data()
        content = self.installs / "My Game" / "prefix"
        content.mkdir()
        (content / "readme.txt").write_bytes(b"game data")
        (content / "game").symlink_to("../..")

        report = migration.migrate(self.legacy, self.target)

        self.assertEqual([], report.removed)
        self.assertTrue((content / "game").is_symlink())

    def test_dry_run_reports_legacy_prefix_cleanup_without_removing(self):
        self._create_legacy_data()
        prefix = self._create_legacy_prefix()

        report = migration.migrate(self.legacy, self.target, dry_run=True)

        self.assertTrue((prefix / "drive_c" / "game").is_symlink())
        self.assertEqual(["legacy prefix link prefix/drive_c/game"], report.removed)
        self.assertIn("Removed:", report.render())
