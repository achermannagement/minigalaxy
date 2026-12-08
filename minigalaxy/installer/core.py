import hashlib
import logging
import os
import re
import shlex
import shutil
import subprocess
import textwrap
import time

from collections import deque
from queue import Empty
from threading import Thread, RLock
from typing import Callable

from minigalaxy import xdg
from minigalaxy.compat import CompatError, CompatibilityService
from minigalaxy.config import Config
from minigalaxy.constants import GAME_LANGUAGE_IDS
from minigalaxy.file_utils import get_available_disk_space, remove_empty_dirs_upwards
from minigalaxy.game import Game
from minigalaxy.launcher import get_execute_commands

from .inventory import InstallerInventory
from .model import InstallException, InstallResult, InstallResultType
from minigalaxy.translation import _

INSTALL_QUEUE = None

# Set up type alias for install progress callbacks in a way that is compatible to py3.11
InstallProgressCallback = Callable[[InstallResult], None]


def check_diskspace(required_size: str | int, location: str) -> bool:
    """Return whether the disk space available is sufficient for the download and install."""
    return get_available_disk_space(location) >= int(required_size)


# result_callback should be 'result_callback: Callable[InstallResult]',
# but that is not yet possible due to the file structure
def enqueue_game_install(result_callback: InstallProgressCallback, *args, **kwargs) -> None:
    global INSTALL_QUEUE
    if not INSTALL_QUEUE:
        INSTALL_QUEUE = InstallerQueue()

    task = InstallTask(result_callback, *args, **kwargs)
    INSTALL_QUEUE.put(task)


def install_game(
        game: Game,
        config: Config,
        installer_inventory: InstallerInventory = None,
        raise_error: bool = False,
        progress_callback: InstallProgressCallback = None
):
    installer = installer_inventory.installer_executable
    language = config.lang
    install_dir = config.install_dir
    keep_installers = config.keep_installers
    create_desktop_file = config.create_applications_file
    service = CompatibilityService(config)

    error_message = ""
    error = None
    logging.info("Installing %d: %s (%s)", installer_inventory.item_id, game.name, installer)

    try:
        if not getattr(installer_inventory, "is_windows_installer", False):
            raise InstallException(_("Only Windows installers can be installed through UMU."))
        verify_installer_integrity(game, installer_inventory, progress_callback)

        progress_callback(InstallResultType.INSTALL_START, game.name)
        service.runner.require_umu()

        fail_on_error(extract_installer(game, installer_inventory, language, service))
        fail_on_error(finalize_install(game))
        fail_on_error(copy_thumbnail(game))

        fail_on_error(postinstaller(game), InstallResultType.POST_INSTALL_FAILURE)

        if create_desktop_file:
            fail_on_error(create_applications_file(game))

        # Remove at end, but only on success. Allows retries without re-download
        fail_on_error(remove_installer(game, installer, install_dir,
                                       keep_installers, installer_inventory))

    except InstallException as exception:
        error = exception
        error_message = exception.message
        # delete invalid files
        if exception.fail_type == InstallResultType.CHECKSUM_ERROR:
            installer_inventory.delete_invalid_files()

    except Exception as exception:
        error = InstallException(_("Unhandled error."), data=exception)
        error.__cause__ = exception
        error_message = error.message

    if error_message:
        logging.error("Error installing game '%s'", game.name, exc_info=error)
        logging.error(error_message)

    if error_message and raise_error:
        if not error:
            error = InstallException(error_message)
        raise error

    return error_message


def fail_on_error(message_to_test: str | tuple, fail_type: InstallResultType = None, data=None) -> int:
    """Raise InstallException when the first argument contains an error message."""
    remaining_args = None
    if isinstance(message_to_test, tuple):
        remaining_args = message_to_test[1:]
        message_to_test = message_to_test[0]

    if message_to_test:
        if not fail_type:
            fail_type = InstallResultType.FAILURE
        if not data and remaining_args:
            data = remaining_args[0]
        raise InstallException(message_to_test, fail_type, data)

    return remaining_args


def verify_installer_integrity(game: Game, installer_inventory: InstallerInventory,
                               progress_callback: InstallProgressCallback) -> None:
    """Calculate and compare checksums. Raise InstallException in case of mismatches."""
    error_messages = []
    invalid_files = {}

    progress_callback(InstallResultType.VERIFY_START, game.name, installer_inventory)
    for installer in installer_inventory.contained_files():
        installer_file_name = os.path.basename(installer)
        if not os.path.exists(installer):
            error_messages.append(_("{} failed to download.").format(installer_file_name))

        if not installer_inventory.has_checksum(installer_file_name):
            logging.warning("Warning. No info about correct %s MD5 checksum", installer_file_name)
            continue

        hash_md5 = hashlib.md5()
        with open(installer, "rb") as installer_file:
            for chunk in iter(lambda: installer_file.read(8 * 1024), b""):
                hash_md5.update(chunk)
        calculated_checksum = hash_md5.hexdigest()

        if installer_inventory.verify_checksum(installer_file_name, calculated_checksum):
            logging.info("%s integrity is preserved. MD5 is: %s", installer_file_name, calculated_checksum)
            progress_callback(InstallResultType.VERIFY_PROGRESS, installer_file_name, calculated_checksum)
        else:
            error_messages.append(_("{} was corrupted. Please download it again.").format(installer_file_name))
            invalid_files[installer] = calculated_checksum

    if error_messages:
        raise InstallException('\n'.join(error_messages), InstallResultType.CHECKSUM_ERROR, invalid_files)


def extract_installer(game: Game, inventory: InstallerInventory, language: str,
                      service: CompatibilityService = None) -> str:
    """Install a Windows GOG installer through UMU."""
    service = service or CompatibilityService()
    return extract_windows(game, inventory.installer_executable, language, service)


def extract_windows(game: Game, installer: str, language: str,
                    service: CompatibilityService = None) -> str:
    if not os.path.exists(game.install_dir):
        os.makedirs(game.install_dir, mode=0o755)

    language_log = os.path.join(game.install_dir, 'minigalaxy_setup_languages.log')
    game_lang = match_game_lang_to_installer(installer, language, language_log)
    logging.info('use %s for installer', game_lang)

    service = service or CompatibilityService()
    context = service.context_for(game)
    service.initialize_prefix(context)
    return extract_with_umu(service, context, installer, game_lang)


def extract_with_umu(service: CompatibilityService, context, installer: str, game_lang: str) -> str:
    """Run the Inno Setup installer, falling back to the wizard when silent mode is rejected."""
    installer_args = [
        "/DIR=c:\\game",
        f"/LANG={game_lang}",
        "/LOG=c:\\install.log",
    ]
    silent_args = [
        "/SAVEINF=c:\\setup.inf",
        '/SP-', '/SILENT', '/NORESTART', '/SUPPRESSMSGBOXES',
    ]

    try:
        command = service.build_for_context(context, installer, [*installer_args, *silent_args])
        result = service.runner.run(command, cwd=context.install_dir)
        _log_install_result(command, result)
        exit_code = result.returncode

        if exit_code not in (0, 2, 5):
            logging.error('Unattended install failed. Try install with wizard dialog.')
            command = service.build_for_context(context, installer, installer_args)
            result = service.runner.run(command, cwd=context.install_dir)
            _log_install_result(command, result)
            exit_code = result.returncode
    except CompatError as error:
        return str(error)

    if exit_code in (2, 5):
        return _("Installation canceled by user.")
    if exit_code != 0:
        return _("UMU extraction failed.")
    return ""


def finalize_install(game: Game) -> str:
    """Create the marker used to identify a Windows install for later launches."""
    if "unins000.exe" not in os.listdir(game.install_dir):
        with open(os.path.join(game.install_dir, "unins000.exe"), "w", encoding="utf-8"):
            pass
    return ""


def copy_thumbnail(game: Game) -> str:
    """Copy cached artwork into the game directory; artwork is optional."""
    new_thumbnail_path = os.path.join(game.install_dir, "thumbnail.jpg")
    if os.path.isfile(new_thumbnail_path) or not game.id:
        return ""
    cached_thumbnail = os.path.join(xdg.cache_dir(), "thumbnails", f"{game.id}.jpg")
    if not os.path.isfile(cached_thumbnail):
        logging.debug("No cached thumbnail available for %s", game.name)
        return ""
    try:
        shutil.copyfile(cached_thumbnail, new_thumbnail_path)
    except OSError:
        logging.warning("Could not copy the thumbnail for %s", game.name, exc_info=True)
    return ""


def get_exec_line(game: Game) -> str:
    """Quote a UMU launch command for the stricter desktop entry Exec syntax."""
    launch_command = get_execute_commands(game)[0]
    environment = getattr(launch_command, "env", {})
    parts = ["env", *[f"{key}={_quote_exec(value)}" for key, value in environment.items()]]
    parts.extend(_quote_exec(entry) for entry in launch_command.command)
    return " ".join(parts)


def get_launch_directory(game: Game) -> str:
    """Directory the launch command must run in; GOG play tasks may need a subdirectory."""
    try:
        launch_command = get_execute_commands(game)[0]
    except (IndexError, OSError, CompatError):
        return game.install_dir
    return launch_command.working_dir or game.install_dir


def create_applications_file(game: Game, override: bool = False) -> str:
    """Create a .desktop file for the given game."""
    applications_dir = xdg.applications_dir()
    path_to_shortcut = applications_dir / f"{game.get_stripped_name(to_path=True)}.desktop"
    local_icon_dir = os.path.join(game.install_dir, 'support')
    local_icon_file = os.path.join(local_icon_dir, 'icon.png')
    desktop_context = {
        "game_bin_path": get_exec_line(game),
        "game_name": game.name,
        "game_install_dir": get_launch_directory(game),
        "game_icon_path": local_icon_file,
    }
    desktop_definition = """\
        [Desktop Entry]
        Type=Application
        Terminal=false
        StartupNotify=true
        PrefersNonDefaultGPU=true
        Exec={game_bin_path}
        Path={game_install_dir}
        Name={game_name}
        Icon={game_icon_path}
        Categories=Game""".format(**desktop_context)

    try:
        applications_dir.mkdir(parents=True, exist_ok=True)
        if path_to_shortcut.is_file():
            if not override:
                return ""
            path_to_shortcut.unlink()

        cached_icon = game.get_cached_icon_path()
        if os.path.exists(cached_icon):
            os.makedirs(local_icon_dir, mode=0o755, exist_ok=True)
            shutil.copy(cached_icon, local_icon_file)

        path_to_shortcut.write_text(textwrap.dedent(desktop_definition), encoding="utf-8")
    except Exception as error:
        if path_to_shortcut.exists():
            path_to_shortcut.unlink()
        return str(error)
    return ""


def remove_installer(game: Game, installer: str, keep_installers_dir: str, keep_installers: bool,
                     inventory: InstallerInventory = None) -> str:
    installer_dir = os.path.dirname(installer)
    if not os.path.isdir(installer_dir):
        return f"No installer directory is present: {installer_dir}"

    installer_root_dirs = [os.path.realpath(xdg.download_dir()), keep_installers_dir]

    if not inventory:
        inventory = InstallerInventory.from_file_system(installer)

    logging.info("Cleaning [%s] - keep_installers:%s", installer_dir, keep_installers)

    try:
        inventory.delete_others()
        if not keep_installers:
            inventory.delete_files()

        remove_empty_dirs_upwards(installer_dir, installer_root_dirs)
    except Exception as error:
        logging.error("Error while removing installer", exc_info=error)
        return str(error)

    return ""


def postinstaller(game: Game) -> str:
    postinst_script = os.path.join(game.install_dir, "support", "postinst.sh")
    if not os.path.isfile(postinst_script):
        return ""
    os.chmod(postinst_script, 0o775)
    stdout, stderr, exitcode = _exe_cmd([postinst_script])
    if exitcode != 0:
        return f"Postinstallation script failed: {postinst_script}"
    return ""


def uninstall_game(game: Game):
    shutil.rmtree(game.install_dir, ignore_errors=True)
    if os.path.isfile(game.status_file_path):
        os.remove(game.status_file_path)
    path_to_shortcut = xdg.applications_dir() / f"{game.get_stripped_name(to_path=True)}.desktop"
    if path_to_shortcut.is_file():
        path_to_shortcut.unlink()


def _quote_exec(entry: str) -> str:
    chars_to_quote = re.compile(r'(["$`\\])', re.ASCII)
    if chars_to_quote.search(entry):
        quoted = f'"{chars_to_quote.sub(r"\\\1", entry)}"'
        return quoted.replace('\\\\', '\\\\\\\\')
    if ' ' in entry:
        return f'"{entry}"'
    return entry


def _log_install_result(command, result) -> None:
    logging.debug("UMU installer command: %s", shlex.join(command.command))
    if result.stdout:
        logging.debug("UMU installer output: %s", result.stdout)
    if result.stderr:
        logging.error("UMU installer error: %s", result.stderr)


def _exe_cmd(cmd, print_output=False):
    std_out = ""
    std_err = ""
    done = False
    return_code = None
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, encoding="utf-8"
    )
    os.set_blocking(process.stdout.fileno(), False)
    os.set_blocking(process.stderr.fileno(), False)
    while not done:
        if std_line := process.stdout.readline():
            std_out += std_line
            if print_output:
                print(std_line, end='')

        if err_line := process.stderr.readline():
            std_err += err_line
            if print_output:
                print(err_line, end='')

        time.sleep(0.02)
        return_code = process.poll()
        line_read = len(std_line) + len(err_line)
        done = return_code is not None and line_read == 0

    process.stdout.close()
    process.stderr.close()

    return std_out, std_err, return_code


# Some installers allow to choose game's language before installation (Divinity Original Sin or XCom EE / XCom 2)
# "--list-languages" option returns "en-US", "fr-FR" etc... for these games.
# Others installers return "French : Français" but disallow to choose game's language before installation.
def match_game_lang_to_installer(installer: str, language: str, output_log_file=None) -> str:
    if not shutil.which('innoextract'):
        return 'en-US'

    stdout, stderr, ret_code = _exe_cmd(["innoextract", installer, "--list-languages"])
    if ret_code != 0:
        logging.error(stderr)
        return "en-US"

    lang_keys = GAME_LANGUAGE_IDS.get(language, [])
    lang_name_regex = re.compile(r'(\w+)\s*:\s*.*')

    if output_log_file is not None:
        logging.info('write setup language data: %s', output_log_file)
        with open(output_log_file, "w", encoding="utf-8") as text_file:
            text_file.write(stdout)

    for line in stdout.split('\n'):
        if not line.startswith(' -'):
            continue

        lang = line[3:]
        if "-" in lang:  # lang must be like "en-US" only.
            if language == lang[0:2]:
                return lang

        elif match := lang_name_regex.match(lang):
            lang_id = match.group(1)
            if lang_id in lang_keys:
                return lang_id

    return "en-US"


class InstallTask:
    """Encapsulates all pieces of information needed to call 'install_game'"""

    def __init__(self, result_callback: InstallProgressCallback | None = None, *args, **kwargs):
        """The first argument must be the progress callback; remaining arguments are passed to install_game."""
        self.game = InstallTask._locate_type_in_args(Game, *args, **kwargs)
        self.installer = InstallTask._locate_type_in_args(InstallerInventory, *args, **kwargs)
        if not result_callback or not callable(result_callback):
            raise ValueError("result_callback is required")
        self.installer_id = self.installer.item_id
        self.title = InstallTask.get_title_for_id(self.game, self.installer_id)
        self.callback = result_callback
        self.arg_array = args
        self.named_args = kwargs

    def execute(self):
        try:
            install_game(*self.arg_array, **self.named_args, raise_error=True, progress_callback=self.notifyStep)
            self.notifyStep(InstallResultType.SUCCESS, self.game.install_dir, None)
        except InstallException as error:
            logging.error("Error installing item %s: %s", self.installer_id, error.message, exc_info=1)
            self.notifyStep(error.fail_type, error.message, error.data)

    def notifyStep(self, result_type: InstallResultType, reason='', details=None):
        '''Small proxy method to be passed to install_game for intermediate progress report'''
        try:
            self.callback(InstallResult(self.installer_id, result_type, reason, details))
        except Exception:
            logging.error("Installation callback handler threw an error:", exc_info=1)

    def __eq__(self, other):
        if not isinstance(other, InstallTask):
            return False
        return self.installer_id == other.installer_id and self.arg_array == other.arg_array

    def __str__(self):
        return f"InstallTask(id={self.installer_id}, args={self.arg_array}, kwargs={str(self.named_args)})"

    @staticmethod
    def _locate_type_in_args(class_type, *args, **kwargs):
        for argument in [*args, *kwargs.values()]:
            if isinstance(argument, class_type):
                return argument
        raise ValueError(f"No instance of {class_type.__name__} in InstallTask constructor arguments")

    @staticmethod
    def get_title_for_id(game: Game, item_id: int):
        if game.id == item_id:
            return game.name
        for dlc in game.dlcs:
            if dlc.get('id') == item_id:
                return dlc.get('title')
        return game.name


class InstallerQueue:
    """Queue with a worker thread that runs only while items are pending."""

    def __init__(self, lock_to_use=RLock()):
        self.queue = deque()
        self.worker = None
        self.active_item = None
        self.state_lock = lock_to_use

    def get(self):
        with self.state_lock:
            if not self.queue:
                raise Empty
            return self.queue.popleft()

    def put(self, item: InstallTask):
        with self.state_lock:
            if self.active_item == item or item in self.queue:
                return False
            logging.debug("Queuing: %s", item)
            self.queue.append(item)
            if not self.worker or not self.worker.is_alive():
                self.worker = Thread(name="InstallerQueue worker", target=self.__install_queued_items)
                self.worker.start()
            return True

    def clear(self):
        with self.state_lock:
            self.queue.clear()

    def is_active(self):
        with self.state_lock:
            return self.active_item and self.worker.is_alive()

    def is_empty(self):
        with self.state_lock:
            return len(self.queue) == 0

    def shutdown(self):
        with self.state_lock:
            self.clear()
            return self.active_item

    def __install_queued_items(self):
        logging.debug("Starting installer thread")
        is_empty = self.is_empty()
        try:
            while not is_empty:
                with self.state_lock:
                    self.active_item = self.get()
                self.active_item.execute()
                with self.state_lock:
                    self.active_item = None
                is_empty = self.is_empty()
        except Empty:
            pass

        with self.state_lock:
            self.active_item = None
            self.worker = None
        logging.debug("Stopping installer thread")
