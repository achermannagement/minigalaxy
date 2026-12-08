"""Application commands shared by all frontends."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from minigalaxy.core import _compat
from minigalaxy.core.auth import AuthService
from minigalaxy.core.events import Error, EventBus, MigrationFinished
from minigalaxy.core.frontend import Frontend
from minigalaxy.core.games import GameService
from minigalaxy.core.library import LibraryService
from minigalaxy.core.presentation import StoreSnapshot
from minigalaxy.core.store import ApplicationStore

LOGGER = logging.getLogger(__name__)


class MinigalaxyApplication:
    """Owns all core services; frontends only dispatch commands and render events."""

    def __init__(self, config, api, download_manager, event_bus: EventBus | None = None,
                 store: ApplicationStore | None = None, frontend: Frontend | None = None,
                 compatibility=None, executor=None) -> None:
        self.config = config
        self.api = api
        self.download_manager = download_manager
        self.events = event_bus or EventBus()
        self.store = store or ApplicationStore()
        self.frontend = frontend
        self.compatibility = compatibility or _compat.discover_compatibility(config)
        self._lock = threading.RLock()
        self._shutdown_done = False
        self._executor = executor or ThreadPoolExecutor(
            max_workers=8, thread_name_prefix="core-command"
        )
        self._own_executor = executor is None
        self.auth = AuthService(config, api, self.events, self.store, frontend)
        self.library = LibraryService(config, api, self.events, self.store)
        self.games = GameService(
            config, api, download_manager, self.events, self.store,
            frontend, self.compatibility, library_service=self.library,
        )
        self.library.game_service = self.games

    def attach_frontend(self, frontend: Frontend) -> None:
        if not isinstance(frontend, Frontend):
            raise TypeError("frontend must implement the Frontend protocol")
        self.frontend = frontend
        self.auth.frontend = frontend
        self.games.frontend = frontend

    def snapshot(self) -> StoreSnapshot:
        return self.store.snapshot()

    def _submit(self, function: Callable, *args, **kwargs) -> Future:
        with self._lock:
            if self._shutdown_done:
                raise RuntimeError("application is shut down")
        future = self._executor.submit(function, *args, **kwargs)

        def report_failure(done: Future) -> None:
            try:
                done.result()
            except Exception as error:
                LOGGER.warning("Command failed: %s", function.__name__, exc_info=True)
                self.events.publish(Error("Command failed", str(error)))

        future.add_done_callback(report_failure)
        return future

    def start(self) -> Future:
        return self._submit(self._start)

    def _start(self) -> bool:
        authenticated = self.auth.login()
        if authenticated or self.store.snapshot().offline:
            self.library.refresh()
            return True
        return False

    def login(self, code: str | None = None) -> Future:
        return self._submit(self.auth.login, code)

    def logout(self) -> Future:
        return self._submit(self.auth.logout)

    def refresh_library(self) -> Future:
        return self._submit(self.library.refresh)

    def set_filters(self, *, search: str | None = None, installed_only: bool | None = None,
                    categories: tuple[str, ...] | None = None,
                    show_hidden: bool | None = None) -> Future:
        return self._submit(
            self.library.set_filters, search=search, installed_only=installed_only,
            categories=categories, show_hidden=show_hidden,
        )

    def download_game(self, game_id: int) -> Future:
        return self._submit(self.games.download_game, game_id)

    def cancel_download(self, game_id: int, download_id: str = "") -> Future:
        return self._submit(self.games.cancel_download, game_id, download_id)

    def install_game(self, game_id: int) -> Future:
        return self._submit(self.games.install_game, game_id)

    def update_game(self, game_id: int) -> Future:
        return self._submit(self.games.update_game, game_id)

    def uninstall_game(self, game_id: int) -> Future:
        return self._submit(self.games.uninstall_game, game_id)

    def launch_game(self, game_id: int) -> Future:
        return self._submit(self.games.launch_game, game_id)

    def set_compat_runtime(self, name: str, path: str = "") -> Future:
        return self._submit(self.games.set_compat_runtime, name, path)

    def set_game_compat_runtime(self, game_id: int, name: str, path: str = "") -> Future:
        return self._submit(self.games.set_game_compat_runtime, game_id, name, path)

    def game_compat_runtime(self, game_id: int) -> tuple[str, str]:
        """Read a game's runtime override.

        Deliberately synchronous: it is a single small JSON read and the frontend needs
        the value on the main thread to preselect a dialog.
        """
        return self.games.game_compat_runtime(game_id)

    def set_game_wrapper_bypass(self, game_id: int, enabled: bool) -> Future:
        return self._submit(self.games.set_game_wrapper_bypass, game_id, enabled)

    def game_wrapper_bypass(self, game_id: int) -> bool:
        return self.games.game_wrapper_bypass(game_id)

    def set_game_variables(self, game_id: int, variables: str) -> Future:
        return self._submit(self.games.set_game_variables, game_id, variables)

    def game_variables(self, game_id: int) -> str:
        """Read a game's launch variables, synchronously for the same reason as the runtime."""
        return self.games.game_variables(game_id)

    def migrate(self, legacy_root: str | Path | None = None,
                target_root: str | Path | None = None, dry_run: bool = False) -> Future:
        return self._submit(self._migrate, legacy_root, target_root, dry_run)

    def _migrate(self, legacy_root, target_root, dry_run):
        from minigalaxy import migration

        report = migration.migrate(
            legacy_root=legacy_root, target_root=target_root, dry_run=dry_run
        )
        render = getattr(report, "render", None)
        message = render() if callable(render) else str(report)
        self.events.publish(MigrationFinished(report, message))
        if self.frontend is not None:
            self.frontend.show_notification(message)
        return report

    def shutdown(self) -> None:
        """Drain pending work and stop all core threads; safe to call twice."""
        with self._lock:
            if self._shutdown_done:
                return
            self._shutdown_done = True
            executor = self._executor
        if threading.current_thread() not in executor._threads:
            executor.shutdown(wait=True, cancel_futures=True)
        self.games.wait_for_idle()
        if hasattr(self.download_manager, "shutdown"):
            self.download_manager.shutdown()
        try:
            from minigalaxy.installer import core as installer_core

            # installer/__init__ re-exports this singleton by value, so read the
            # queue from the defining module after enqueue_game_install rebinds it.
            queue = getattr(installer_core, "INSTALL_QUEUE", None)
            if queue is not None:
                active_item = queue.shutdown()
                worker = getattr(queue, "worker", None)
                if worker is not None and worker is not threading.current_thread():
                    worker.join(timeout=10.0)
                if active_item is not None and self.frontend is not None:
                    self.frontend.show_notification(
                        f"{getattr(active_item, 'title', 'Installation')} "
                        "will continue in the background"
                    )
        except ImportError:
            pass
        self.events.close(drain=True)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.shutdown()
