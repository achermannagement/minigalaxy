import logging
import os
import shutil
import subprocess
from pathlib import Path

from minigalaxy import xdg
from minigalaxy.compat.model import CompatContext, CompatError, UmuCommand
from minigalaxy.compat.runtime import BUILTIN_PATHS, DEFAULT_UMU_BINARY, DEFAULT_GAME_ID, config_text


def prefix_path(context: CompatContext) -> Path:
    return Path(xdg.prefixes_dir()) / str(context.game_id)


def _relocate_fake_c_drive(c_drive: Path, drive_c: Path) -> None:
    """Move data from a bogus real dosdevices/c: directory into drive_c."""
    for entry in list(c_drive.iterdir()):
        target = drive_c / entry.name
        if entry.is_symlink():
            entry.unlink()
        elif entry.is_dir():
            shutil.copytree(entry, target, dirs_exist_ok=True)
            shutil.rmtree(entry)
        else:
            shutil.copy2(entry, target)
            entry.unlink()
    c_drive.rmdir()


class UmuRunner:
    def __init__(self, binary: str = DEFAULT_UMU_BINARY):
        self.binary = binary or DEFAULT_UMU_BINARY

    def require_umu(self) -> None:
        if not shutil.which(self.binary):
            raise CompatError(
                f"{self.binary} was not found in PATH. Install UMU to install or launch Windows games."
            )

    def prepare_prefix(self, context: CompatContext) -> Path:
        prefix = prefix_path(context)
        install_dir = Path(context.install_dir)
        if not install_dir.is_dir():
            install_dir.mkdir(parents=True, exist_ok=True)

        dosdevices = prefix / "dosdevices"
        drive_c = prefix / "drive_c"
        dosdevices.mkdir(parents=True, exist_ok=True)
        drive_c.mkdir(parents=True, exist_ok=True)

        c_drive = dosdevices / "c:"
        if not c_drive.is_symlink() and c_drive.is_dir():
            logging.warning("Repairing %s: moving its contents to %s", c_drive, drive_c)
            _relocate_fake_c_drive(c_drive, drive_c)
        if not c_drive.exists():
            c_drive.symlink_to("../drive_c", target_is_directory=True)

        game_link = drive_c / "game"
        if game_link.is_symlink() or game_link.is_file():
            game_link.unlink()
        elif game_link.exists():
            raise CompatError(f"Cannot recreate prefix link; {game_link} is a directory.")

        relative_target = os.path.relpath(install_dir, drive_c)
        game_link.symlink_to(relative_target, target_is_directory=True)
        return prefix

    def build(self, context: CompatContext, executable: str, args=()) -> UmuCommand:
        self.require_umu()
        self._validate_runtime(context)
        prefix = self.prepare_prefix(context)

        env = {
            "GAMEID": str(context.umu_game_id or DEFAULT_GAME_ID),
            "STORE": "gog",
            "WINEPREFIX": str(prefix),
            "PROTONPATH": context.runtime.path,
            "UMU_RUNTIME_UPDATE": "0",
        }
        if context.runtime.no_proton:
            env["UMU_NO_PROTON"] = "1"

        command = [self.binary, str(executable), *[str(arg) for arg in args]]
        return UmuCommand(command=command, env=env)

    def run(self, command: UmuCommand, cwd=None) -> subprocess.CompletedProcess:
        env = {**os.environ, **command.env}
        logging.debug("Running UMU command: %s", command.command)
        try:
            return subprocess.run(
                command.command,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        except FileNotFoundError as error:
            raise CompatError(f"{self.binary} could not be executed: {error}") from error

    def popen(self, command: UmuCommand, cwd=None) -> subprocess.Popen:
        env = {**os.environ, **command.env}
        logging.debug("Starting UMU command: %s", command.command)
        try:
            return subprocess.Popen(
                command.command,
                cwd=cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except FileNotFoundError as error:
            raise CompatError(f"{self.binary} could not be executed: {error}") from error

    def _validate_runtime(self, context: CompatContext) -> None:
        path = context.runtime.path
        if path not in BUILTIN_PATHS and not Path(path).expanduser().exists():
            raise CompatError(
                f"Compatibility runtime '{context.runtime.name}' was not found at {path}. "
                "Select an installed runtime or a different custom path."
            )


def configured_umu_binary(config) -> str:
    return config_text(config, "compat_umu_binary") or DEFAULT_UMU_BINARY
