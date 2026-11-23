from dataclasses import dataclass


class CompatError(RuntimeError):
    """Raised when the compatibility runtime cannot be used."""


@dataclass
class CompatRuntime:
    key: str
    name: str
    path: str
    no_proton: bool = False


@dataclass
class CompatContext:
    game_id: str
    install_dir: str
    runtime: CompatRuntime
    umu_game_id: str = "0"
    umu_binary: str = "umu-run"


@dataclass
class UmuCommand:
    command: list[str]
    env: dict[str, str]
