import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from unittest import TestCase, mock
from unittest.mock import MagicMock

from minigalaxy import Platform, launcher
from minigalaxy.compat import CompatError, CompatibilityService, UmuCommand
from minigalaxy.game import Game, InfoKey
from minigalaxy.launch_command import LaunchCommand


class CompatConfig:
    def __init__(self, runtime="GE-Proton", runtime_path="", game_id=""):
        self.compat_runtime = runtime
        self.compat_runtime_path = runtime_path
        self.compat_game_id = game_id


class FakeGame:
    def __init__(self, game_id=123, install_dir="", info=None, name="Test Game"):
        self.id = game_id
        self.install_dir = str(install_dir)
        self.name = name
        self.info = info or {}

    def get_info(self, key, default=""):
        return self.info.get(key, default)

    def get_install_directory_name(self):
        return self.name.replace(" ", "")


class LauncherCompatibilityTest(TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        self.prefix_root = self.root / "prefixes"
        self.game_dir = self.root / "game"
        self.game_dir.mkdir()

        prefixes_patch = mock.patch("minigalaxy.xdg.prefixes_dir", return_value=self.prefix_root)
        self.mock_prefixes = prefixes_patch.start()
        self.addCleanup(prefixes_patch.stop)

        which_patch = mock.patch("minigalaxy.compat.umu.shutil.which", return_value="/usr/bin/umu-run")
        self.mock_which = which_patch.start()
        self.addCleanup(which_patch.stop)

    def _game(self, info=None, name="Test Game"):
        return FakeGame(game_id=123, install_dir=self.game_dir, info=info, name=name)

    def _service(self, config=None):
        return CompatibilityService(config or CompatConfig())

    def test_ge_proton_command_and_env(self):
        command = self._service().build(self._game(), "Game.exe", ["--fullscreen"])

        self.assertEqual(["umu-run", "Game.exe", "--fullscreen"], command.command)
        self.assertEqual({
            "GAMEID": "0",
            "STORE": "gog",
            "WINEPREFIX": str(self.prefix_root / "123"),
            "PROTONPATH": "GE-Proton",
            "UMU_RUNTIME_UPDATE": "0",
        }, command.env)

    def test_wine_ge_command_and_env(self):
        service = self._service(CompatConfig(runtime="Wine-GE"))
        command = service.build(self._game(), "Game.exe")

        self.assertEqual(["umu-run", "Game.exe"], command.command)
        self.assertEqual("1", command.env["UMU_NO_PROTON"])
        self.assertEqual("Wine-GE", command.env["PROTONPATH"])
        self.assertEqual(str(self.prefix_root / "123"), command.env["WINEPREFIX"])

    def test_custom_runtime_command_and_env(self):
        runtime_path = self.root / "GE-Proton9-10"
        runtime_path.mkdir()
        service = self._service(CompatConfig(runtime="custom", runtime_path=str(runtime_path)))
        command = service.build(self._game(), "Game.exe")

        self.assertEqual(["umu-run", "Game.exe"], command.command)
        self.assertEqual(str(runtime_path), command.env["PROTONPATH"])
        self.assertNotIn("UMU_NO_PROTON", command.env)
        self.assertEqual("gog", command.env["STORE"])

    def test_per_game_override_and_config_override(self):
        game = self._game(info={"compat_game_id": "gog-98765"})
        command = self._service(CompatConfig(game_id="config-id")).build(game, "Game.exe")

        self.assertEqual("gog-98765", command.env["GAMEID"])
        self.assertEqual(str(self.prefix_root / "123"), command.env["WINEPREFIX"])

        config_command = self._service(CompatConfig(game_id="config-id")).build(self._game(), "Game.exe")
        self.assertEqual("config-id", config_command.env["GAMEID"])

    def test_prefix_link_is_recreated_before_command(self):
        prefix = self.prefix_root / "123"
        c_drive = prefix / "dosdevices" / "c:"
        c_drive.mkdir(parents=True)
        link = c_drive / "game"
        link.symlink_to("/old/install/dir", target_is_directory=True)

        self._service().build(self._game(), "Game.exe")

        self.assertTrue(c_drive.is_symlink())
        self.assertEqual((prefix / "drive_c").resolve(), c_drive.resolve())
        game_link = prefix / "drive_c" / "game"
        self.assertTrue(game_link.is_symlink())
        self.assertEqual(self.game_dir.resolve(), game_link.resolve())

    def test_prefix_with_real_c_drive_is_repaired(self):
        prefix = self.prefix_root / "123"
        c_drive = prefix / "dosdevices" / "c:"
        (c_drive / "users" / "player").mkdir(parents=True)
        (c_drive / "users" / "player" / "data.txt").write_text("keep", encoding="utf-8")

        self._service().build(self._game(), "Game.exe")

        self.assertTrue(c_drive.is_symlink())
        self.assertEqual("keep", (prefix / "drive_c" / "users" / "player" / "data.txt").read_text())

    def test_runtime_catalog_is_data_driven(self):
        from minigalaxy.compat import available_runtimes

        self.assertEqual(["GE-Proton", "Wine-GE", "custom"],
                         [runtime.key for runtime in available_runtimes()])

    def test_missing_umu_raises_clear_error(self):
        self.mock_which.return_value = None
        with self.assertRaisesRegex(CompatError, "umu-run was not found in PATH"):
            self._service().build(self._game(), "Game.exe")

    def test_missing_custom_runtime_raises_clear_error(self):
        service = self._service(CompatConfig(runtime="custom", runtime_path=str(self.root / "missing")))
        with self.assertRaisesRegex(CompatError, "was not found at"):
            service.build(self._game(), "Game.exe")

    def test_primary_play_task_uses_umu_without_wine_start(self):
        game = Game("Test Game", game_id=123, install_dir=str(self.game_dir))
        info = {
            "playTasks": [{
                "isPrimary": True,
                "path": "Binaries\\Game.exe",
                "arguments": '-windowed -lang "en-US"',
            }]
        }
        (self.game_dir / "goggame-123.info").write_text(json.dumps(info), encoding="utf-8")
        files = os.listdir(self.game_dir)

        commands = launcher.get_windows_launch_commands(game, files, self._service())

        self.assertEqual(1, len(commands))
        self.assertEqual([
            "umu-run",
            str(self.game_dir / "Binaries" / "Game.exe"),
            "-windowed", "-lang", "en-US",
        ], commands[0].command)
        self.assertEqual("goginfo", commands[0].name)
        self.assertEqual("gog", commands[0].env["STORE"])

    def _play_task_commands(self, task_overrides):
        (self.game_dir / "DOSBOX").mkdir()
        (self.game_dir / "DOSBOX" / "dosbox.exe").write_text("", encoding="utf-8")
        task = {
            "isPrimary": True,
            "path": "DOSBOX\\dosbox.exe",
            "arguments": '-conf "..\\dosbox_xcomud.conf" -c "exit"',
        }
        task.update(task_overrides)
        info = {"playTasks": [task]}
        (self.game_dir / "goggame-123.info").write_text(json.dumps(info), encoding="utf-8")
        game = Game("Test Game", game_id=123, install_dir=str(self.game_dir))
        commands = launcher.get_windows_launch_commands(game, os.listdir(self.game_dir), self._service())
        return commands[0]

    def test_play_task_working_directory_is_honoured(self):
        command = self._play_task_commands({"workingDir": "DOSBOX"})

        self.assertEqual(str(self.game_dir / "DOSBOX"), command.working_dir)
        self.assertEqual([
            "umu-run",
            str(self.game_dir / "DOSBOX" / "dosbox.exe"),
            "-conf", "..\\dosbox_xcomud.conf", "-c", "exit",
        ], command.command)

    def test_missing_play_task_working_directory_uses_install_dir(self):
        command = self._play_task_commands({})

        self.assertEqual("", command.working_dir)

    def test_nonexistent_play_task_working_directory_is_ignored(self):
        command = self._play_task_commands({"workingDir": "Missing"})

        self.assertEqual("", command.working_dir)

    def test_launch_runs_in_play_task_working_directory(self):
        service = MagicMock()
        service.runner.popen.return_value = MagicMock()
        working_dir = str(self.game_dir / "DOSBOX")
        command = LaunchCommand("goginfo", ["umu-run", "dosbox.exe"], working_dir=working_dir)

        with mock.patch("minigalaxy.launcher.get_compat_service", return_value=service):
            error, _process = launcher.run_game_subprocess(self._game(), command)

        self.assertEqual("", error)
        self.assertEqual(working_dir, service.runner.popen.call_args.kwargs["cwd"])

    def test_launcher_ignores_native_linux_markers(self):
        files = ["thumbnail.jpg", "start.sh", "dosbox", "scummvm", "game"]
        with self.assertRaises(FileNotFoundError):
            launcher.determine_launcher_type(files)
        self.assertEqual(Platform.WINDOWS, launcher.determine_launcher_type(["unins000.exe"]))

    def test_unsupported_install_is_never_launched(self):
        service = self._service()
        (self.game_dir / "start.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        game = self._game(info={"compat": "unsupported"})
        with mock.patch("minigalaxy.launcher.get_compat_service", return_value=service), \
                mock.patch("subprocess.Popen") as mock_popen:
            self.assertIn("unsupported native Linux install", launcher.start_game(game, LaunchCommand("x", ["x"])))
            mock_popen.assert_not_called()

    def test_removed_native_install_is_no_longer_blocked(self):
        service = self._service()
        game = FakeGame(game_id=123, install_dir=self.root / "missing", info={"compat": "unsupported"})
        self.assertTrue(service.is_supported(game))

    def test_windows_install_replaces_native_flag(self):
        service = self._service()
        (self.game_dir / "unins000.exe").write_text("", encoding="utf-8")
        game = self._game(info={"compat": "unsupported"})
        self.assertTrue(service.is_supported(game))

    def test_config_and_regedit_tools_go_through_umu(self):
        game = self._game()
        service = MagicMock()
        with mock.patch("minigalaxy.launcher.get_compat_service", return_value=service):
            launcher.config_game(game)
            launcher.regedit_game(game)

        self.assertEqual([mock.call(game, "winecfg.exe"), mock.call(game, "regedit.exe")],
                         service.popen.call_args_list)

    def test_winetricks_raises_clear_error(self):
        with self.assertRaisesRegex(CompatError, "winetricks is not supported"):
            launcher.winetricks_game(self._game())

    def test_no_direct_wine_calls_remain(self):
        for path in (Path(launcher.__file__), Path(__file__).parent / ".." / "minigalaxy" / "installer" / "core.py"):
            source = path.resolve().read_text(encoding="utf-8")
            self.assertNotIn("get_wine_path", source)
            self.assertNotIn("WINEPREFIX=", source)
            self.assertNotIn("'wine'", source)
            self.assertNotIn('"wine"', source)

    def test_run_game_subprocess_passes_umu_env(self):
        process = MagicMock()
        service = MagicMock()
        service.runner.popen.return_value = process
        command = LaunchCommand("Game.exe", ["umu-run", "Game.exe"])
        command.env = {"GAMEID": "123"}

        with mock.patch("minigalaxy.launcher.get_compat_service", return_value=service):
            error, result = launcher.run_game_subprocess(self._game(), command)

        self.assertEqual("", error)
        self.assertIs(process, result)
        service.runner.popen.assert_called_once_with(
            UmuCommand(command.command, {"GAMEID": "123"}), cwd=str(self.game_dir)
        )

    def test_game_that_exits_immediately_is_reported(self):
        process = MagicMock()
        process.wait.return_value = 5
        process.communicate.return_value = (b"runtime exited", None)
        game = self._game()
        with mock.patch.object(
            launcher, "check_if_game_start_process_spawned_final_process", return_value=False
        ):
            error = launcher.check_if_game_started_correctly(process, game)

        # The exit code must survive: it is the only real evidence of what went wrong.
        self.assertIn("code 5", error)
        self.assertIn("runtime exited", error)

    def test_silent_early_exit_is_still_reported(self):
        process = MagicMock()
        process.wait.return_value = 1
        process.communicate.return_value = (b"", None)
        with mock.patch.object(
            launcher, "check_if_game_start_process_spawned_final_process", return_value=False
        ):
            error = launcher.check_if_game_started_correctly(process, self._game())

        self.assertIn("code 1", error)

    def test_game_still_running_after_grace_period_is_not_an_error(self):
        process = MagicMock()
        process.wait.side_effect = subprocess.TimeoutExpired("umu-run", 3)
        self.assertEqual("", launcher.check_if_game_started_correctly(process, self._game()))

    def test_early_exit_with_a_surviving_child_is_not_an_error(self):
        process = MagicMock()
        process.wait.return_value = 0
        ps_output = f"user {os.getpid() + 10} 1 0 12:00 ? 00:00:00 /game/TestGame\n".encode()
        with mock.patch.object(subprocess, "check_output", return_value=ps_output):
            self.assertEqual(
                "", launcher.check_if_game_started_correctly(process, self._game(name="Test Game"))
            )

    def test_process_check_accepts_child_process(self):
        game = self._game(name="Test Game")
        ps_output = f"user {os.getpid() + 10} 1 0 12:00 ? 00:00:00 /game/TestGame\n".encode()
        with mock.patch.object(subprocess, "check_output", return_value=ps_output):
            self.assertTrue(launcher.check_if_game_start_process_spawned_final_process(game))

    def test_process_check_survives_a_failing_ps(self):
        game = self._game(name="Test Game")
        with mock.patch.object(subprocess, "check_output", side_effect=OSError("no ps")):
            self.assertFalse(launcher.check_if_game_start_process_spawned_final_process(game))

    def test_unexpected_popen_failure_returns_a_message(self):
        service = MagicMock()
        service.runner.popen.side_effect = PermissionError("nope")
        command = LaunchCommand("Game.exe", ["umu-run", "Game.exe"])

        with mock.patch("minigalaxy.launcher.get_compat_service", return_value=service):
            error, process = launcher.run_game_subprocess(self._game(), command)

        self.assertIn("Game.exe", error)
        self.assertIsNone(process)

    def test_watcher_reports_the_exit_code(self):
        process = MagicMock()
        process.wait.return_value = 5
        process.stdout.readline.side_effect = [b"boom\n", b""]
        reported = []

        launcher.watch_game_process(process, reported.append)
        self._join_watcher_thread()

        self.assertEqual(1, len(reported))
        self.assertEqual(5, reported[0].returncode)
        self.assertIn("boom", reported[0].output)

    def test_watcher_thread_is_a_daemon(self):
        process = MagicMock()
        process.wait.return_value = 0
        process.stdout.readline.return_value = b""

        with mock.patch.object(launcher.threading, "Thread") as thread:
            launcher.watch_game_process(process, lambda _info: None)

        self.assertTrue(thread.call_args.kwargs["daemon"])

    def test_watcher_survives_a_raising_callback(self):
        process = MagicMock()
        process.wait.return_value = 3
        process.stdout.readline.return_value = b""

        def _boom(_info):
            raise RuntimeError("callback exploded")

        launcher.watch_game_process(process, _boom)
        self._join_watcher_thread()

    def _join_watcher_thread(self):
        for thread in threading.enumerate():
            if thread.name == "game-process-watcher":
                thread.join(timeout=5)


class WrapperBypassTest(TestCase):
    """The per-game dgVoodoo bypass, reconciled from the launch command's directory."""

    MARKER = "dgVoodoo".encode("utf-16-le")

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.game_dir = Path(temp_dir.name) / "PRG_ENG"
        self.game_dir.mkdir()
        for name in ("ddraw.dll", "D3DImm.dll"):
            (self.game_dir / name).write_bytes(self.MARKER + b"stub")
        (self.game_dir / "d3drm.dll").write_bytes(b"microsoft")

    def _command(self):
        executable = str(self.game_dir / "DarkOmen.exe")
        return LaunchCommand("goginfo", ["umu-run", executable], executable=executable)

    def _game(self, bypass):
        return FakeGame(info={InfoKey.BYPASS_DGVOODOO: bypass})

    def test_enabling_moves_dgvoodoo_out_of_the_executable_directory(self):
        launcher.apply_wrapper_bypass(self._game(True), self._command())

        self.assertFalse((self.game_dir / "ddraw.dll").exists())
        self.assertFalse((self.game_dir / "D3DImm.dll").exists())
        self.assertTrue((self.game_dir / "d3drm.dll").is_file())

    def test_disabling_puts_them_back(self):
        launcher.apply_wrapper_bypass(self._game(True), self._command())
        launcher.apply_wrapper_bypass(self._game(False), self._command())

        self.assertTrue((self.game_dir / "ddraw.dll").is_file())
        self.assertTrue((self.game_dir / "D3DImm.dll").is_file())

    def test_a_command_without_an_executable_is_a_no_op(self):
        launcher.apply_wrapper_bypass(self._game(True), LaunchCommand("goginfo", ["umu-run"]))

        self.assertTrue((self.game_dir / "ddraw.dll").is_file())

    def test_enable_and_shift_applied_by_start_game(self):
        # The bypass is reconciled before the process is spawned, not after.
        process = MagicMock()
        process.wait.side_effect = subprocess.TimeoutExpired("umu-run", 3)
        service = MagicMock()
        service.runner.popen.return_value = process
        command = self._command()

        with mock.patch("minigalaxy.launcher.get_compat_service", return_value=service), \
                mock.patch.object(launcher, "watch_game_process"):
            error = launcher.start_game(self._game(True), command)

        self.assertEqual("", error)
        self.assertFalse((self.game_dir / "ddraw.dll").exists())

    def test_wrapper_failure_does_not_block_the_launch(self):
        process = MagicMock()
        process.wait.side_effect = subprocess.TimeoutExpired("umu-run", 3)
        service = MagicMock()
        service.runner.popen.return_value = process

        with mock.patch("minigalaxy.launcher.get_compat_service", return_value=service), \
                mock.patch.object(launcher, "watch_game_process"), \
                mock.patch.object(launcher.wrappers, "apply_bypass", side_effect=OSError("nope")):
            error = launcher.start_game(self._game(True), self._command())

        self.assertEqual("", error)
        service.runner.popen.assert_called_once()


class LaunchCommandConfigTest(TestCase):
    def _configured_command(self, values):
        game = MagicMock()
        game.get_info.side_effect = lambda key, default="": values.get(key, default)
        command = LaunchCommand("run", ["umu-run", "/games/game.exe"])
        command.apply_game_launch_config(game)
        return command.command

    def test_env_assignment_in_command_becomes_env_prefix(self):
        self.assertEqual(
            ["env", "PROTON_USE_WINED3D=1", "umu-run", "/games/game.exe"],
            self._configured_command({"command": "PROTON_USE_WINED3D=1"}),
        )

    def test_extra_arguments_stay_after_executable(self):
        self.assertEqual(
            ["umu-run", "/games/game.exe", "-windowed"],
            self._configured_command({"command": "-windowed"}),
        )

    def test_mixed_env_assignment_and_argument(self):
        self.assertEqual(
            ["env", "A=1", "umu-run", "/games/game.exe", "--flag"],
            self._configured_command({"command": "A=1 --flag"}),
        )
