import json
import logging
import os
import re
import shlex
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass

from minigalaxy import Platform
from minigalaxy.compat import CompatError, CompatibilityService, UmuCommand
from minigalaxy.compat import wrappers
from minigalaxy.constants import (
    BINARY_NAMES_TO_IGNORE,
    GAME_OUTPUT_TAIL_LINES,
    STARTUP_GRACE_SECONDS,
)
from minigalaxy.game import InfoKey
from minigalaxy.launch_command import LaunchCommand
from minigalaxy.translation import _


@dataclass(frozen=True)
class GameExit:
    """The outcome of a launch that outlived the startup probe."""

    returncode: int
    elapsed: float
    output: tuple[str, ...] = ()

    @property
    def output_tail(self) -> str:
        return "\n".join(self.output).strip()


def get_compat_service() -> CompatibilityService:
    return CompatibilityService()


def start_game(game, execute_command: LaunchCommand, on_exit=None) -> str:
    """Launch a game and return "" on success or a human readable error.

    on_exit, when given, is called with a GameExit once the launched process ends.
    It is only wired up when the launch looks successful, so a failure detected here
    is never reported twice.
    """
    started_at = time.monotonic()
    service = get_compat_service()
    error_message = _prepare_launch(game, execute_command, service)
    process = None
    if not error_message:
        error_message, process = run_game_subprocess(game, execute_command, service)
    if not error_message:
        error_message = check_if_game_started_correctly(process, game)
    if not error_message:
        watch_game_process(process, on_exit, started_at)
    if error_message:
        logging.error(_("Failed to start {}:").format(game.name))
        logging.error("Cause of error: %s", error_message)
    return error_message


def _prepare_launch(game, execute_command, service) -> str:
    """Everything that must succeed before a process is spawned."""
    if not execute_command:
        return "Cannot launch game, because no command to execute was specified"
    try:
        service.require_supported(game)
    except CompatError as error:
        return str(error)
    error_message = set_fps_display(game)
    if error_message:
        return error_message
    apply_wrapper_bypass(game, execute_command)
    return ""


def get_execute_commands(game) -> list[LaunchCommand]:
    service = get_compat_service()
    service.require_supported(game)

    files = os.listdir(game.install_dir)
    determine_launcher_type(files)
    launch_commands = get_windows_launch_commands(game, files, service)

    for launch_command in launch_commands:
        launch_command.apply_game_launch_config(game=game)

    logging.info("Launch commands for %s:", game.name)
    for launch_command in launch_commands:
        logging.info("Launch commands for %s: %s", game.name, launch_command.name)

    return launch_commands


def determine_launcher_type(files):
    if "unins000.exe" in files:
        return Platform.WINDOWS
    if any(re.match(r"^goggame-\d+\.info$", file) for file in files):
        return Platform.WINDOWS
    if any(file.lower().endswith((".exe", ".lnk")) for file in files):
        return Platform.WINDOWS
    raise FileNotFoundError("No Windows executable was found in the game directory.")


def get_windows_exe_cmd_from_goggame_info(game, file: str, service: CompatibilityService = None):
    service = service or get_compat_service()
    with open(file, 'r', encoding="utf-8") as info_file:
        info = json.load(info_file)

    for task in info.get("playTasks", []):
        if not task.get('isPrimary', False) or "path" not in task:
            continue
        path = task["path"].replace("\\", os.sep)
        executable = os.path.join(game.install_dir, path)
        arguments = shlex.split(task.get("arguments", ""))
        working_dir = get_play_task_working_dir(game.install_dir, task)
        logging.debug("%s contains execute command [%s]", file, ' '.join([executable, *arguments]))
        return service.build(game, executable, arguments), working_dir

    return None


def get_play_task_working_dir(install_dir: str, task: dict) -> str:
    """Resolve the working directory a play task expects, or "" when it has none."""
    working_dir = str(task.get("workingDir", "") or "").strip().replace("\\", os.sep)
    if not working_dir:
        return ""
    path = working_dir if os.path.isabs(working_dir) else os.path.join(install_dir, working_dir)
    path = os.path.normpath(path)
    return path if os.path.isdir(path) else ""


def get_windows_launch_commands(game, files, service: CompatibilityService = None) -> list[LaunchCommand]:
    service = service or get_compat_service()
    launch_commands = []
    umu_command = None

    goggame_file = os.path.join(game.install_dir, f'goggame-{game.id}.info')
    if os.path.exists(goggame_file):
        info_command = get_windows_exe_cmd_from_goggame_info(game, goggame_file, service)
        if info_command:
            umu_command, working_dir = info_command
            launch_commands.append(_launch_command(umu_command, "goginfo", working_dir))

    if not launch_commands:
        launch_files = [file for file in files if re.match(r"^Launch .*\.lnk$", file)]
        if launch_files:
            executable = os.path.join(game.install_dir, launch_files[0])
            launch_commands.append(_launch_command(service.build(game, executable), launch_files[0]))
            logging.debug("using link file [%s] as execute command", launch_files[0])

    if not launch_commands:
        for file in files:
            if os.path.splitext(file.upper())[-1] not in [".EXE", ".LNK"]:
                continue
            if file in BINARY_NAMES_TO_IGNORE:
                continue
            executable = os.path.join(game.install_dir, file)
            launch_commands.append(_launch_command(service.build(game, executable), file))

    return launch_commands


def config_game(game):
    return get_compat_service().popen(game, "winecfg.exe")


def regedit_game(game):
    return get_compat_service().popen(game, "regedit.exe")


def winetricks_game(game):
    raise CompatError(
        "winetricks is not supported by the UMU compatibility service. "
        "Use the registry tool or configure the prefix manually."
    )


def set_fps_display(game):
    # Enable FPS Counter for Nvidia or AMD (Mesa) users
    if game.get_info(InfoKey.SHOW_FPS):
        os.environ["__GL_SHOW_GRAPHICS_OSD"] = "1"
        os.environ["GALLIUM_HUD"] = "simple,fps"
        os.environ["VK_INSTANCE_LAYERS"] = "VK_LAYER_MESA_overlay"
    else:
        os.environ["__GL_SHOW_GRAPHICS_OSD"] = "0"
        os.environ["GALLIUM_HUD"] = ""
        os.environ["VK_INSTANCE_LAYERS"] = ""
    return ""


def apply_wrapper_bypass(game, launch_command: LaunchCommand) -> None:
    """Make the install directory match the game's dgVoodoo bypass setting.

    Runs on every launch so the setting is reconciled in both directions and a game
    update that reinstates the wrapper DLLs is handled without the user noticing.
    """
    executable = getattr(launch_command, "executable", "")
    directory = os.path.dirname(executable)
    if not directory:
        return
    enabled = bool(game.get_info(InfoKey.BYPASS_DGVOODOO))
    try:
        moved, restored = wrappers.apply_bypass(directory, enabled)
    except OSError:
        logging.exception("Could not reconcile the dgVoodoo bypass for %s", game.name)
        return
    if moved:
        logging.info("Disabled dgVoodoo for %s: %s", game.name, ", ".join(moved))
    if restored:
        logging.info("Re-enabled dgVoodoo for %s: %s", game.name, ", ".join(restored))


def run_game_subprocess(game, launch_command: LaunchCommand, service: CompatibilityService = None):
    service = service or get_compat_service()
    command = UmuCommand(launch_command.command, getattr(launch_command, "env", {}))
    cwd = getattr(launch_command, "working_dir", "") or game.install_dir
    error_message = ""
    process = None
    try:
        process = service.runner.popen(command, cwd=cwd)
    except CompatError as error:
        error_message = str(error)
    except OSError as error:
        error_message = _("Could not start {}: {}").format(launch_command.name, error)

    return error_message, process


def check_if_game_started_correctly(process, game):
    """Probe a freshly started launch for an immediate failure.

    A wrapper that is still alive after STARTUP_GRACE_SECONDS counts as started; it may
    spawn the real game and exit, or need a long time to map a window, and neither is
    visible from here. Anything that exits early is reported with its exit code.
    """
    try:
        returncode = process.wait(timeout=float(STARTUP_GRACE_SECONDS))
    except subprocess.TimeoutExpired:
        return ""

    if check_if_game_start_process_spawned_final_process(game):
        return ""

    detail = _("The launch process exited with code {}.").format(returncode)
    output = _read_remaining_output(process)
    if output:
        detail = f"{detail}\n{output}"
    return detail


def _read_remaining_output(process) -> str:
    """Drain a finished process and return its output, or "" when unavailable."""
    if getattr(process, "stdout", None) is None:
        return ""
    try:
        stdout, _stderr = process.communicate()
    except (OSError, ValueError):
        return ""
    if not stdout:
        return ""
    return stdout.decode("utf-8", errors="replace").strip()


def check_if_game_start_process_spawned_final_process(game) -> bool:
    """Whether a wrapper handed off to a process that is still running."""
    try:
        ps_ef = subprocess.check_output(["ps", "-ef"]).decode("utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return False
    for ps in ps_ef.split("\n"):
        ps_split = ps.split()
        if len(ps_split) < 2:
            continue
        if not ps_split[1].isdigit():
            continue
        if int(ps_split[1]) > os.getpid() and game.get_install_directory_name() in ps:
            return True
    return False


def watch_game_process(process, on_exit=None, started_at=None):
    """Watch a launched process until it ends and report the outcome.

    This is the only place that observes how a game ends, so it is where the exit code
    finally becomes available. The thread is a daemon: Minigalaxy must stay able to
    quit while a game is running.
    """
    if process is None:
        return
    started = time.monotonic() if started_at is None else started_at

    def _watch():
        output = _drain_output(process)
        returncode = _wait_for_exit(process)
        if returncode is None:
            return
        logging.info("Game process exited with code %s", returncode)
        _report_exit(on_exit, returncode, time.monotonic() - started, output)

    thread = threading.Thread(target=_watch, name="game-process-watcher", daemon=True)
    thread.start()


def _drain_output(process):
    """Forward game output to the log and keep the tail for failure reports."""
    output = deque(maxlen=GAME_OUTPUT_TAIL_LINES)
    try:
        for line in iter(process.stdout.readline, b""):
            text = line.decode("utf-8", errors="replace").rstrip()
            output.append(text)
            logging.debug("[game] %s", text)
    except (OSError, ValueError) as error:
        logging.debug("Stopped reading game output: %s", error)
    finally:
        try:
            process.stdout.close()
        except (OSError, ValueError, AttributeError):
            pass
    return output


def _wait_for_exit(process):
    try:
        return process.wait()
    except (OSError, ValueError) as error:
        logging.debug("Could not read the game exit code: %s", error)
        return None


def _report_exit(on_exit, returncode, elapsed, output) -> None:
    if on_exit is None:
        return
    try:
        on_exit(GameExit(returncode=returncode, elapsed=elapsed, output=tuple(output)))
    except Exception:
        logging.exception("Handling the game exit failed")


def _launch_command(umu_command: UmuCommand, name: str, working_dir: str = "") -> LaunchCommand:
    executable = umu_command.command[1] if len(umu_command.command) > 1 else ""
    launch_command = LaunchCommand(
        name=name, command=umu_command.command, working_dir=working_dir, executable=executable
    )
    launch_command.env = umu_command.env
    return launch_command
