import os
from collections.abc import Mapping
from pathlib import Path

APP_ID = "io.github.sharkwouter.Minigalaxy"


def _getenv(env: Mapping[str, str] | None, name: str) -> str | None:
    if env is None:
        return os.environ.get(name)
    return env.get(name)


def _home(env: Mapping[str, str] | None) -> Path:
    home = _getenv(env, "HOME")
    return Path(home).expanduser() if home else Path.home()


def _base_dir(env: Mapping[str, str] | None, name: str, fallback: str) -> Path:
    value = _getenv(env, name)
    if value and os.path.isabs(value):
        return Path(value).expanduser()
    return _home(env) / fallback


def config_home(env: Mapping[str, str] | None = None) -> Path:
    return _base_dir(env, "XDG_CONFIG_HOME", ".config")


def data_home(env: Mapping[str, str] | None = None) -> Path:
    return _base_dir(env, "XDG_DATA_HOME", ".local/share")


def state_home(env: Mapping[str, str] | None = None) -> Path:
    return _base_dir(env, "XDG_STATE_HOME", ".local/state")


def cache_home(env: Mapping[str, str] | None = None) -> Path:
    return _base_dir(env, "XDG_CACHE_HOME", ".cache")


def runtime_home(env: Mapping[str, str] | None = None) -> Path:
    value = _getenv(env, "XDG_RUNTIME_DIR")
    if value and os.path.isabs(value):
        return Path(value).expanduser()
    uid = os.getuid() if hasattr(os, "getuid") else 1000
    return Path(f"/run/user/{uid}")


def config_dir(env: Mapping[str, str] | None = None) -> Path:
    return config_home(env) / APP_ID


def data_dir(env: Mapping[str, str] | None = None) -> Path:
    return data_home(env) / APP_ID


def state_dir(env: Mapping[str, str] | None = None) -> Path:
    return state_home(env) / APP_ID


def cache_dir(env: Mapping[str, str] | None = None) -> Path:
    return cache_home(env) / APP_ID


def runtime_dir(env: Mapping[str, str] | None = None) -> Path:
    return runtime_home(env) / APP_ID


def applications_dir(env: Mapping[str, str] | None = None) -> Path:
    return data_home(env) / "applications"


def default_install_dir(env: Mapping[str, str] | None = None) -> Path:
    return data_dir(env) / "games"


def download_dir(env: Mapping[str, str] | None = None) -> Path:
    override = _getenv(env, "MINIGALAXY_DOWNLOAD_DIR")
    if override:
        return Path(override).expanduser()
    return data_dir(env) / "downloads"


def prefixes_dir(env: Mapping[str, str] | None = None) -> Path:
    return data_dir(env) / "prefixes"


def log_file(env: Mapping[str, str] | None = None) -> Path:
    return state_dir(env) / "log" / "minigalaxy.log"


def game_state_dir(env: Mapping[str, str] | None = None) -> Path:
    return state_dir(env) / "games"


def categories_file(env: Mapping[str, str] | None = None) -> Path:
    return state_dir(env) / "library.json"
