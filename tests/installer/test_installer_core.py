import json
import subprocess
import tempfile
from pathlib import Path
from unittest import TestCase, mock
from unittest.mock import MagicMock

from minigalaxy import Platform
from minigalaxy.compat import CompatibilityService
from minigalaxy.game import Game
from minigalaxy.installer import core as installer
from minigalaxy.installer.inventory import InstallerInventory
from minigalaxy.launch_command import LaunchCommand


class InstallConfig:
    lang = "en"
    install_dir = ""
    keep_installers = False
    create_applications_file = False
    compat_runtime = "GE-Proton"
    compat_runtime_path = ""
    compat_game_id = ""


class InstallCoreCompatibilityTest(TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        self.prefix_root = self.root / "prefixes"
        self.game_dir = self.root / "game"
        self.game_dir.mkdir()
        self.installer_path = str(self.root / "setup_game.exe")

        prefixes_patch = mock.patch("minigalaxy.xdg.prefixes_dir", return_value=self.prefix_root)
        prefixes_patch.start()
        self.addCleanup(prefixes_patch.stop)

        which_patch = mock.patch("minigalaxy.compat.umu.shutil.which", return_value="/usr/bin/umu-run")
        which_patch.start()
        self.addCleanup(which_patch.stop)

        language_patch = mock.patch.object(installer, "match_game_lang_to_installer", return_value="en-US")
        language_patch.start()
        self.addCleanup(language_patch.stop)

        self.game = Game("Test Game", game_id=123, install_dir=str(self.game_dir))
        self.config = InstallConfig()
        self.config.install_dir = str(self.root)

    def _service(self):
        return CompatibilityService(self.config)

    def _result(self, code=0):
        return subprocess.CompletedProcess(["umu-run"], code, stdout="", stderr="")

    def test_silent_install_uses_exact_umu_command_and_env(self):
        service = self._service()
        service.initialize_prefix = MagicMock()
        service.runner.run = MagicMock(return_value=self._result())

        error = installer.extract_windows(self.game, self.installer_path, "en", service)

        self.assertEqual("", error)
        command = service.runner.run.call_args.args[0]
        self.assertEqual([
            "umu-run", self.installer_path,
            "/DIR=c:\\game", "/LANG=en-US", "/LOG=c:\\install.log",
            "/SAVEINF=c:\\setup.inf", "/SP-", "/SILENT", "/NORESTART", "/SUPPRESSMSGBOXES",
        ], command.command)
        self.assertEqual({
            "GAMEID": "0",
            "STORE": "gog",
            "WINEPREFIX": str(self.prefix_root / "123"),
            "PROTONPATH": "GE-Proton",
            "UMU_RUNTIME_UPDATE": "0",
        }, command.env)

    def test_failed_silent_install_falls_back_to_wizard(self):
        service = self._service()
        service.initialize_prefix = MagicMock()
        service.runner.run = MagicMock(side_effect=[self._result(1), self._result(0)])

        error = installer.extract_windows(self.game, self.installer_path, "en", service)

        self.assertEqual("", error)
        self.assertEqual(2, service.runner.run.call_count)
        fallback = service.runner.run.call_args_list[1].args[0]
        self.assertEqual([
            "umu-run", self.installer_path,
            "/DIR=c:\\game", "/LANG=en-US", "/LOG=c:\\install.log",
        ], fallback.command)

    def test_cancel_and_failure_are_distinct(self):
        service = self._service()
        service.initialize_prefix = MagicMock()

        service.runner.run = MagicMock(return_value=self._result(2))
        self.assertEqual("Installation canceled by user.",
                         installer.extract_windows(self.game, self.installer_path, "en", service))

        service.runner.run = MagicMock(return_value=self._result(1))
        self.assertEqual("UMU extraction failed.",
                         installer.extract_windows(self.game, self.installer_path, "en", service))

    def test_prefix_is_prepared_for_install(self):
        service = self._service()
        service.runner.run = MagicMock(return_value=self._result())
        context = service.context_for(self.game)

        service.initialize_prefix(context)

        prefix = self.prefix_root / "123"
        self.assertTrue((prefix / "dosdevices" / "c:").is_symlink())
        link = prefix / "drive_c" / "game"
        self.assertEqual(self.game_dir.resolve(), link.resolve())
        self.assertEqual(2, service.runner.run.call_count)
        self.assertEqual("wineboot.exe", service.runner.run.call_args_list[0].args[0].command[1])
        self.assertEqual("regedit.exe", service.runner.run.call_args_list[1].args[0].command[1])
        self.assertEqual("gog", service.runner.run.call_args_list[1].args[0].env["STORE"])

    def test_linux_installer_is_rejected_before_umu(self):
        inventory = InstallerInventory()
        inventory.target_platform = Platform.LINUX
        inventory.installer_executable = str(self.root / "setup_game.sh")

        error = installer.install_game(self.game, self.config, installer_inventory=inventory)

        self.assertEqual("Only Windows installers can be installed through UMU.", error)

    def test_missing_cached_thumbnail_does_not_fail_install(self):
        with mock.patch("minigalaxy.xdg.cache_dir", return_value=self.root / "cache"):
            self.assertEqual("", installer.copy_thumbnail(self.game))
        self.assertFalse((self.game_dir / "thumbnail.jpg").exists())

    def test_missing_cached_thumbnail_is_only_logged_for_debugging(self):
        with mock.patch("minigalaxy.xdg.cache_dir", return_value=self.root / "cache"):
            with self.assertLogs(level="DEBUG") as captured:
                installer.copy_thumbnail(self.game)

        output = "\n".join(captured.output)
        self.assertIn("No cached thumbnail available", output)
        self.assertNotIn("Traceback", output)

    def test_cached_thumbnail_is_copied(self):
        cache = self.root / "cache" / "thumbnails"
        cache.mkdir(parents=True)
        (cache / f"{self.game.id}.jpg").write_bytes(b"artwork")
        with mock.patch("minigalaxy.xdg.cache_dir", return_value=self.root / "cache"):
            self.assertEqual("", installer.copy_thumbnail(self.game))

        self.assertEqual(b"artwork", (self.game_dir / "thumbnail.jpg").read_bytes())

    def test_synthetic_uninstall_marker_created(self):
        self.assertEqual("", installer.finalize_install(self.game))
        self.assertTrue((self.game_dir / "unins000.exe").is_file())

    def test_exec_line_uses_umu_command_and_environment(self):
        launch_command = LaunchCommand("Game.exe", ["umu-run", "/game/Game.exe"])
        launch_command.env = {"GAMEID": "123", "STORE": "gog"}
        with mock.patch.object(installer, "get_execute_commands", return_value=[launch_command]):
            self.assertEqual("env GAMEID=123 STORE=gog umu-run /game/Game.exe", installer.get_exec_line(self.game))

    def test_desktop_file_uses_xdg_applications_dir(self):
        applications_dir = self.root / "applications"
        launch_command = LaunchCommand("Game.exe", ["umu-run", "/game/Game.exe"])
        launch_command.env = {"GAMEID": "123"}
        with mock.patch("minigalaxy.xdg.applications_dir", return_value=applications_dir), \
                mock.patch.object(installer, "get_exec_line", return_value="env GAMEID=123 umu-run /game/Game.exe"), \
                mock.patch.object(self.game, "get_cached_icon_path", return_value=str(self.root / "missing.png")):
            error = installer.create_applications_file(self.game)

        self.assertEqual("", error)
        desktop_file = applications_dir / "Test Game.desktop"
        self.assertTrue(desktop_file.is_file())
        content = desktop_file.read_text(encoding="utf-8")
        self.assertIn("Exec=env GAMEID=123 umu-run /game/Game.exe", content)
        self.assertIn("PrefersNonDefaultGPU=true", content)

    def test_desktop_file_uses_play_task_working_directory(self):
        applications_dir = self.root / "applications"
        dosbox_dir = self.game_dir / "DOSBOX"
        dosbox_dir.mkdir()
        (dosbox_dir / "dosbox.exe").write_text("", encoding="utf-8")
        info = {
            "playTasks": [{
                "isPrimary": True,
                "path": "DOSBOX\\dosbox.exe",
                "workingDir": "DOSBOX",
            }]
        }
        (self.game_dir / "goggame-123.info").write_text(json.dumps(info), encoding="utf-8")
        with mock.patch("minigalaxy.xdg.applications_dir", return_value=applications_dir), \
                mock.patch.object(self.game, "get_cached_icon_path", return_value=str(self.root / "missing.png")):
            error = installer.create_applications_file(self.game)

        self.assertEqual("", error)
        content = (applications_dir / "Test Game.desktop").read_text(encoding="utf-8")
        self.assertIn(f"Path={dosbox_dir}", content)

    def test_linux_extraction_helpers_are_removed(self):
        for name in ("extract_linux", "get_game_size_from_unzip", "extract_by_wine", "verify_disk_space"):
            self.assertFalse(hasattr(installer, name), name)

    def test_installer_integer_arguments(self):
        self.assertTrue(installer.check_diskspace(0, str(self.root)))
