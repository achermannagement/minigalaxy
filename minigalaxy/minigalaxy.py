#!/usr/bin/env python3
"""Command line entry point. Frontends are imported only after argument parsing."""

from __future__ import annotations

import argparse
import contextlib
import importlib
import inspect
import logging
import os
import platform
import shutil
import signal
import sys
import tempfile
from pathlib import Path

import requests

from minigalaxy.version import VERSION

APPLICATION_NAME = "Minigalaxy"
LOGGER = logging.getLogger(__name__)

FRONTEND_CANDIDATES = {
    "gtk": (
        ("minigalaxy.ui.frontend", "GtkFrontend"),
        ("minigalaxy.ui.gtk_frontend", "GtkFrontend"),
        ("minigalaxy.ui.gtk", "GtkFrontend"),
    ),
    "tui": (
        ("minigalaxy.tui.app", "TuiFrontend"),
        ("minigalaxy.tui.app", "MinigalaxyTui"),
        ("minigalaxy.ui.tui", "TuiFrontend"),
    ),
}


def cli_params(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A simple GOG client")
    parser.add_argument("--ui", choices=("auto", "gtk", "tui"), default="auto",
                        help="frontend to use (default: auto)")
    parser.add_argument("--migrate", action="store_true",
                        help="migrate data from Minigalaxy 1.x")
    parser.add_argument("--from", dest="from_path", type=Path,
                        help="legacy root to migrate from")
    parser.add_argument("--dry-run", action="store_true",
                        help="show what migration would do without writing")
    parser.add_argument("--reset", action="store_true",
                        help="reset the current (2.x) configuration")
    parser.add_argument("-v", "--version", action="version", version=VERSION)
    parser.add_argument("command", nargs="?", choices=("migrate",), default=None)
    args = parser.parse_args(argv)
    if args.command == "migrate":
        args.migrate = True
    return args


def _path_from_xdg(function: str, legacy: str) -> Path:
    try:
        from minigalaxy import xdg
        return Path(getattr(xdg, function)())
    except ImportError:
        from minigalaxy import paths
        return Path(getattr(paths, legacy))


def config_path() -> Path:
    return _path_from_xdg("config_dir", "CONFIG_DIR") / "config.json"


def runtime_dir() -> Path:
    try:
        from minigalaxy import xdg
        return Path(xdg.runtime_dir())
    except ImportError:
        return Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir())


def setup_logging() -> None:
    log_file = _path_from_xdg("log_file", "LOG_FILE_PATH")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    log_level = logging.DEBUG if os.environ.get("MG_DEBUG") else logging.INFO
    logging.basicConfig(
        filename=str(log_file), filemode="w", level=log_level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        encoding="utf-8", force=True,
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.WARNING)
    logging.getLogger().addHandler(handler)


def reset_new_layout() -> None:
    for function, legacy in (
        ("config_dir", "CONFIG_DIR"),
        ("state_dir", "CACHE_DIR"),
        ("cache_dir", "CACHE_DIR"),
    ):
        target = _path_from_xdg(function, legacy)
        if target != Path.home():
            shutil.rmtree(target, ignore_errors=True)


@contextlib.contextmanager
def single_instance_lock():
    """Return True when this is the only running instance."""
    try:
        import fcntl
    except ImportError:
        yield True
        return
    directory = runtime_dir()
    directory.mkdir(parents=True, exist_ok=True)
    handle = (directory / "minigalaxy.lock").open("w")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield True
    except BlockingIOError:
        yield False
    finally:
        handle.close()


def select_frontend_name(ui: str) -> str:
    if ui != "auto":
        return ui
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        return "gtk"
    return "tui"


def load_frontend(ui: str, application):
    """Import and construct the selected frontend (never called before parsing)."""
    name = select_frontend_name(ui)
    for module_name, class_name in FRONTEND_CANDIDATES[name]:
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            continue
        frontend_class = getattr(module, class_name, None)
        if frontend_class is None:
            continue
        try:
            parameters = inspect.signature(frontend_class).parameters
        except (TypeError, ValueError):
            parameters = {}
        if "application" in parameters:
            return frontend_class(application=application)
        if "app" in parameters:
            return frontend_class(app=application)
        if "config" in parameters:
            return frontend_class(config=application.config, api=application.api,
                                  application=application)
        return frontend_class(application)
    raise RuntimeError(f"No {name} frontend is available")


def run_migration(args: argparse.Namespace):
    from minigalaxy import migration

    report = migration.migrate(
        legacy_root=args.from_path, dry_run=args.dry_run
    )
    render = getattr(report, "render", None)
    message = render() if callable(render) else str(report)
    print(message)
    return report


def maybe_auto_migrate(args: argparse.Namespace) -> None:
    if args.reset or config_path().is_file():
        return
    try:
        run_migration(argparse.Namespace(from_path=args.from_path, dry_run=args.dry_run))
    except ImportError:
        LOGGER.info("Migration module is not available yet")
    except Exception:
        LOGGER.warning("Automatic migration failed", exc_info=True)


def main(argv: list[str] | None = None) -> int:
    args = cli_params(argv)
    setup_logging()

    if args.reset:
        reset_new_layout()
    if args.migrate:
        run_migration(args)
        return 0
    maybe_auto_migrate(args)

    from minigalaxy.api import Api
    from minigalaxy.config import Config
    from minigalaxy.core import EventBus, MinigalaxyApplication
    from minigalaxy.download_manager import DownloadManager

    os.environ.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

    config = Config()
    session = requests.Session()
    session.headers.update({
        "User-Agent": f"Minigalaxy/{VERSION} (Linux {platform.machine()})"
    })
    api = Api(config, session)
    download_manager = DownloadManager(session, config)
    application = MinigalaxyApplication(config, api, download_manager, EventBus())

    with single_instance_lock() as acquired:
        if not acquired:
            print("Minigalaxy is already running")
            return 1
        frontend = load_frontend(args.ui, application)
        application.attach_frontend(frontend)

        def request_shutdown(*_args):
            try:
                application.shutdown()
            finally:
                frontend.close()

        for signal_name in ("SIGINT", "SIGTERM"):
            with contextlib.suppress(ValueError, AttributeError):
                signal.signal(getattr(signal, signal_name), request_shutdown)

        try:
            application.start()
            frontend.run()
        finally:
            application.shutdown()
            frontend.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
