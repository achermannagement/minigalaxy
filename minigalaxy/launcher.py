import json
import logging
import os
import re
import shlex
import subprocess
import threading

from minigalaxy import Platform
from minigalaxy.compat import CompatError, CompatibilityService, UmuCommand
from minigalaxy.constants import BINARY_NAMES_TO_IGNORE
from minigalaxy.game import InfoKey
from minigalaxy.launch_command import LaunchCommand
from minigalaxy.translation import _


def get_compat_service() -> CompatibilityService:
    return CompatibilityService()


def start_game(game, execute_command: LaunchCommand) -> str:
    error_message = ""
    process = None
    service = get_compat_service()
    if not execute_command:
        error_message = "Cannot launch game, because no command to execute was specified"
    if not error_message:
        try:
            service.require_supported(game)
        except CompatError as error:
            error_message = str(error)
    if not error_message:
        error_message = set_fps_display(game)
    if not error_message:
        error_message, process = run_game_subprocess(game, execute_command, service)
    if not error_message:
        error_message = check_if_game_started_correctly(process, game)
    if not error_message:
        send_game_output_to_stdout(process)
    if error_message:
        logging.error(_("Failed to start {}:").format(game.name), exc_info=1)
        logging.error("Cause of error: %s", error_message)
    return error_message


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


def run_game_subprocess(game, launch_command: LaunchCommand, service: CompatibilityService = None):
    service = service or get_compat_service()
    command = UmuCommand(launch_command.command, getattr(launch_command, "env", {}))
    cwd = getattr(launch_command, "working_dir", "") or game.install_dir
    try:
        process = service.runner.popen(command, cwd=cwd)
        error_message = ""
    except CompatError as error:
        process = None
        error_message = str(error)
    except FileNotFoundError:
        process = None
        error_message = _("No executable {} was found in {}").format(launch_command.name, game.install_dir)

    return error_message, process


def check_if_game_started_correctly(process, game):
    error_message = ""
    try:
        process.wait(timeout=float(3))
        error_message = "Game start process has finished prematurely"
    except subprocess.TimeoutExpired:
        pass

    if error_message in ["Game start process has finished prematurely"]:
        error_message = check_if_game_start_process_spawned_final_process(error_message, game)

    if error_message:
        stdout, _ = process.communicate()
        error_message = stdout.decode("utf-8")
    return error_message


def check_if_game_start_process_spawned_final_process(error_message, game):
    ps_ef = subprocess.check_output(["ps", "-ef"]).decode("utf-8")
    ps_list = ps_ef.split("\n")
    for ps in ps_list:
        ps_split = ps.split()
        if len(ps_split) < 2:
            continue
        if not ps_split[1].isdigit():
            continue
        if int(ps_split[1]) > os.getpid() and game.get_install_directory_name() in ps:
            error_message = ""
            break
    return error_message


def send_game_output_to_stdout(process):
    def _internal_call(process):
        for line in iter(process.stdout.readline, b''):
            print(line.decode('utf-8'), end='')
        process.stdout.close()
        process.wait()

    thread = threading.Thread(target=_internal_call, args=(process,))
    thread.start()


def _launch_command(umu_command: UmuCommand, name: str, working_dir: str = "") -> LaunchCommand:
    launch_command = LaunchCommand(name=name, command=umu_command.command, working_dir=working_dir)
    launch_command.env = umu_command.env
    return launch_command
