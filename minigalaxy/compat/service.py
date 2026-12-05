from importlib.resources import as_file
from pathlib import Path

from minigalaxy.compat.model import CompatError, CompatContext, CompatRuntime
from minigalaxy.compat.runtime import (
    DEFAULT_GAME_ID,
    available_runtimes,
    config_text,
    resolve_runtime,
    resolve_runtime_for,
    runtime_choices,
)
from minigalaxy.compat.umu import UmuRunner, configured_umu_binary, prefix_path
from minigalaxy.resources import get_data_file

GAME_ID_INFO_KEY = "compat_game_id"
COMPAT_INFO_KEY = "compat"


class CompatibilityService:
    def __init__(self, config=None, runner: UmuRunner | None = None):
        if config is None:
            from minigalaxy.config import Config

            config = Config()
        self.config = config
        self.runner = runner or UmuRunner(configured_umu_binary(config))

    @property
    def runtime(self) -> CompatRuntime:
        """The globally configured runtime, for callers without a game."""
        return resolve_runtime(self.config)

    def available_runtimes(self) -> list[CompatRuntime]:
        return available_runtimes()

    def runtime_choices(self) -> list[CompatRuntime]:
        """Everything a picker can offer: runtime tokens plus installed builds."""
        return runtime_choices()

    def runtime_for(self, game) -> CompatRuntime:
        return resolve_runtime_for(self.config, game)

    def set_runtime(self, name: str, path: str = "") -> None:
        self.config.compat_runtime = name
        self.config.compat_runtime_path = path

    def context_for(self, game, game_id_override: str = "") -> CompatContext:
        override = game_id_override or self._info_value(game, GAME_ID_INFO_KEY)
        override = override or config_text(self.config, "compat_game_id")
        override = override or DEFAULT_GAME_ID
        return CompatContext(
            game_id=str(getattr(game, "id", 0) or 0),
            install_dir=str(getattr(game, "install_dir", "") or ""),
            runtime=self.runtime_for(game),
            umu_game_id=str(override),
            umu_binary=self.runner.binary,
        )

    def build(self, game, executable: str, args=(), game_id_override: str = ""):
        return self.runner.build(
            self.context_for(game, game_id_override=game_id_override),
            executable,
            args,
        )

    def build_for_context(self, context: CompatContext, executable: str, args=()):
        return self.runner.build(context, executable, args)

    def prepare_prefix(self, context: CompatContext):
        return self.runner.prepare_prefix(context)

    def initialize_prefix(self, context: CompatContext) -> None:
        fresh = not (prefix_path(context) / "system.reg").exists()
        self.runner.prepare_prefix(context)
        if not fresh:
            return

        self.runner.run(self.runner.build(context, "wineboot.exe"), cwd=context.install_dir)
        with as_file(get_data_file("wine_disable_menubuilder.reg")) as registry_file:
            command = self.runner.build(context, "regedit.exe", ["/S", str(registry_file)])
        self.runner.run(command, cwd=context.install_dir)

    def run(self, game, executable: str, args=(), game_id_override: str = "", cwd=None):
        if cwd is None:
            cwd = getattr(game, "install_dir", "") or None
        command = self.build(game, executable, args, game_id_override=game_id_override)
        return self.runner.run(command, cwd=cwd)

    def popen(self, game, executable: str, args=(), game_id_override: str = "", cwd=None):
        if cwd is None:
            cwd = getattr(game, "install_dir", "") or None
        command = self.build(game, executable, args, game_id_override=game_id_override)
        return self.runner.popen(command, cwd=cwd)

    def is_supported(self, game) -> bool:
        if self._info_value(game, COMPAT_INFO_KEY) != "unsupported":
            return True
        # Migration flags the install that existed at migration time. Once the
        # game is removed or reinstalled with a Windows installer, that flag is
        # stale and must not block installing or launching the game again.
        return not self._has_native_linux_install(getattr(game, "install_dir", ""))

    def require_supported(self, game) -> None:
        if not self.is_supported(game):
            raise CompatError(
                f"{getattr(game, 'name', 'This game')} is an unsupported native Linux install. Reinstall it "
                "with the Windows installer to run it through UMU."
            )

    @staticmethod
    def _has_native_linux_install(install_dir) -> bool:
        if not install_dir:
            return False
        path = Path(str(install_dir))
        if not path.is_dir():
            return False
        if (path / "unins000.exe").is_file():
            return False
        return not any(path.glob("goggame-*.info"))

    @staticmethod
    def _info_value(game, key: str) -> str:
        loader = getattr(game, "load_minigalaxy_info_json", None)
        if callable(loader):
            value = loader().get(key, "")
        else:
            getter = getattr(game, "get_info", None)
            value = getter(key) if callable(getter) else ""
        return value.strip().lower() if isinstance(value, str) else ""
