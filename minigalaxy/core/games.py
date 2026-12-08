"""Game lifecycle commands: download, install, update, uninstall and launch."""

from __future__ import annotations

import logging
import os
import threading
import time
import urllib.parse
from pathlib import Path

from minigalaxy import Platform
from minigalaxy.api import ApiUnavailable
from minigalaxy.constants import STARTUP_WINDOW_SECONDS
from minigalaxy.game import Game, InfoKey
from minigalaxy.installer.inventory import InstallerInventory

from minigalaxy.core import _compat
from minigalaxy.core.events import (
    DownloadProgress, Error, EventBus, GameStateChanged, InstallProgress
)
from minigalaxy.core.state import GameState, State
from minigalaxy.core.store import ApplicationStore

LOGGER = logging.getLogger(__name__)

BUSY_STATES = frozenset({
    State.QUEUED, State.DOWNLOADING, State.INSTALLING,
    State.UNINSTALLING, State.UPDATING, State.VERIFYING,
})


def _xdg_path(function_name: str, legacy_name: str) -> Path:
    try:
        from minigalaxy import xdg
        return Path(getattr(xdg, function_name)())
    except ImportError:
        from minigalaxy import paths
        return Path(getattr(paths, legacy_name))


def download_root() -> Path:
    return _xdg_path("download_dir", "DOWNLOAD_DIR")


def cache_root() -> Path:
    return _xdg_path("cache_dir", "CACHE_DIR")


def _complete_kept_inventory(keep_dir: Path):
    if not keep_dir.is_dir():
        return None
    for candidate in sorted(keep_dir.glob("**/*"), key=lambda path: path.stat().st_mtime):
        if not candidate.is_file():
            continue
        if not os.access(candidate, os.X_OK) and candidate.suffix not in (".exe", ".sh"):
            continue
        try:
            inventory = InstallerInventory.from_file_system(str(candidate))
        except Exception:
            continue
        if not inventory.is_windows_installer:
            continue
        if inventory.is_complete():
            return inventory
    return None


def filename_from_url(url: str) -> str:
    path = urllib.parse.unquote(urllib.parse.urlsplit(url).path)
    return path.rsplit("/", 1)[-1]


class GameService:
    def __init__(self, config, api, download_manager, event_bus: EventBus,
                 store: ApplicationStore, frontend=None, compatibility=None,
                 library_service=None) -> None:
        self.config = config
        self.api = api
        self.download_manager = download_manager
        self.events = event_bus
        self.store = store
        self.frontend = frontend
        self.compatibility = compatibility
        self.library_service = library_service
        self._lock = threading.RLock()
        self._downloads: dict[int, list] = {}
        self._inventories: dict[int, object] = {}
        self._verified_files: dict[int, int] = {}
        self.store.set_downloads_provider(self.active_downloads)

    def active_downloads(self) -> tuple:
        """The single source of truth for rows shown on the downloads page."""
        with self._lock:
            return tuple(d for downloads in self._downloads.values() for d in downloads)

    def transition(self, game_id: int, state: State, *, progress: int | None = None,
                   message: str = "") -> GameState | None:
        current = self.store.get_game_state(game_id)
        if current is None:
            return None
        updated = self.store.update_game_state(
            game_id, state=state,
            progress=current.progress if progress is None else progress,
            message=message or current.message,
        )
        if updated is not None:
            self.events.publish(
                GameStateChanged(game_id, state, progress=updated.progress, dlc_title=message)
            )
        return updated

    def set_installable(self, game_id: int, installable: bool) -> None:
        self.store.update_game_state(game_id, installable=installable)

    def _require_game(self, game_id: int) -> Game:
        game = self.store.get_game(game_id)
        if game is None:
            raise KeyError(f"Unknown game id: {game_id}")
        return game

    def _state(self, game_id: int) -> GameState:
        state = self.store.get_game_state(game_id)
        if state is None:
            raise KeyError(f"Unknown game id: {game_id}")
        return state

    def _has_capability(self, method: str) -> bool:
        return callable(getattr(self.compatibility, method, None))

    def _require_supported(self, game: Game) -> None:
        if self._has_capability("require_supported"):
            self.compatibility.require_supported(game)

    def download_game(self, game_id: int, *, update: bool = False,
                      dlc_title: str = "") -> bool:
        """Prepare and enqueue all download files for a game or update."""
        game = self._require_game(game_id)
        state = self._state(game_id)
        if state.state in BUSY_STATES:
            return False
        try:
            info = _compat.get_download_info(
                self.api, game, dlc_title=dlc_title, lang=getattr(self.config, "lang", "en")
            )
        except ApiUnavailable as error:
            LOGGER.warning("Could not get download info for %s: %s", game.name, error)
            self.events.publish(Error("Download error", str(error), game_id))
            return False
        except Exception as error:
            LOGGER.warning("Could not get download info for %s", game.name, exc_info=True)
            self.events.publish(Error("Download error", str(error), game_id))
            return False
        if not info or not info.get("files"):
            self.events.publish(Error("Download error", "No download link found", game_id))
            return False

        game.set_install_dir(self.config.install_dir)
        target_dir = self._download_directory(game, info)
        target_dir.mkdir(parents=True, exist_ok=True)
        previous_state = state.state
        self.store.update_game_state(
            game_id, predownload_state=previous_state,
            state=State.UPDATING if update else State.QUEUED,
        )
        self.events.publish(
            GameStateChanged(game_id, State.UPDATING if update else State.QUEUED)
        )

        prepared = self._create_downloads(game_id, game, info, target_dir, update, dlc_title)
        if prepared is None:
            return False
        inventory, downloads = prepared

        if not self._has_disk_space(game_id, game, inventory):
            return False

        try:
            inventory.save()
        except OSError as error:
            LOGGER.warning("Could not save installer inventory", exc_info=True)
            self.events.publish(Error("Download error", str(error), game_id))
            self._restore_state(game_id)
            return False
        with self._lock:
            self._downloads[game_id] = downloads
            self._inventories[game_id] = inventory
        self.config.add_ongoing_download(game_id)
        self.download_manager.download(downloads)
        return True

    def _create_downloads(self, game_id, game, info, target_dir, update, dlc_title):
        inventory = InstallerInventory()
        inventory.item_id = game.id
        inventory.target_platform = Platform.WINDOWS
        download_type = _download_type(update, dlc_title)
        downloads = []
        seen = set()
        try:
            for index, file_info in enumerate(info["files"]):
                url = self.api.get_real_download_link(file_info["downlink"])
                size_info = self.api.get_download_file_info(file_info["downlink"])
                destination = target_dir / filename_from_url(url)
                if str(destination) in seen:
                    # The download manager treats a save_location as the identity of
                    # a download and would silently drop the duplicate, so the file
                    # set could never complete and the rows would stick forever.
                    raise RuntimeError(f"Duplicate download destination {destination.name}")
                seen.add(str(destination))
                inventory.set_path_once(str(destination))
                inventory.add_file(str(destination), size_info)
                downloads.append(self._make_download(
                    game_id, game, url, str(destination), download_type, size_info, index,
                    len(info["files"]),
                ))
        except Exception as error:
            self.events.publish(Error("Download error", str(error), game_id))
            self._restore_state(game_id)
            return None
        return inventory, downloads

    def _has_disk_space(self, game_id, game, inventory) -> bool:
        try:
            from minigalaxy.installer import check_diskspace
            enough_space = check_diskspace(inventory.get_expected_total_size(), game.install_dir)
        except Exception:
            LOGGER.warning("Could not check disk space", exc_info=True)
            enough_space = True
        if not enough_space:
            self.events.publish(
                Error("Download error", "Not enough disk space to install game", game_id)
            )
            self.config.remove_ongoing_download(game_id)
            self._restore_state(game_id)
        return enough_space

    def _make_download(self, game_id, game, url, destination, download_type, size_info,
                       index, total):
        from minigalaxy.download import Download

        download = Download(
            url=url,
            save_location=destination,
            download_type=download_type,
            expected_size=getattr(size_info, "size", None),
            game=game,
        )
        download.number = index + 1
        download.out_of_amount = total

        def on_progress(percentage):
            self.store.update_game_state(game_id, progress=int(percentage))
            self.events.publish(
                DownloadProgress(destination, game_id, int(percentage), "progress")
            )

        def on_finish(_save_location):
            self._download_finished(game_id, download)

        def on_cancel():
            self._download_canceled(game_id, download)

        download.on_progress(on_progress)
        download.on_finish(on_finish)
        download.on_cancel(on_cancel)
        return download

    def _download_directory(self, game: Game, info: dict) -> Path:
        if getattr(self.config, "keep_installers", False):
            root = Path(self.config.install_dir) / "installer" / game.get_install_directory_name()
        else:
            root = download_root() / game.get_install_directory_name()
        name = info.get("name", game.name)
        return root / Game.strip_string(name, to_path=True)

    def _download_finished(self, game_id: int, download) -> None:
        """Deregister one finished file; install once no sibling is still running.

        The finished row is dropped unconditionally. Doing that only for the last
        finisher left every earlier file of a multi-part installer stuck on the
        downloads page forever.
        """
        with self._lock:
            tracked = self._downloads.get(game_id, [])
            remaining = [d for d in tracked if d is not download and d.terminal_state is None]
            self._downloads[game_id] = remaining
            inventory = self._inventories.get(game_id)
            if not remaining:
                self._inventories.pop(game_id, None)
        if remaining:
            return
        self.config.remove_ongoing_download(game_id)
        self.events.publish(DownloadProgress(str(download.save_location), game_id, 100, "completed"))
        if inventory is not None:
            update = getattr(download.download_type, "name", "") == "GAME_UPDATE"
            if not self.install_game(game_id, inventory, update=update):
                # the download succeeded but cannot be installed; without this the
                # tile would sit on "Cancel download" with nothing left to cancel
                self._restore_state(game_id)

    def _download_canceled(self, game_id: int, download) -> None:
        """Abort the whole file set: a partial installer can never be installed."""
        with self._lock:
            siblings = [d for d in self._downloads.get(game_id, []) if d is not download]
            self._downloads.pop(game_id, None)
            self._inventories.pop(game_id, None)
        for other in siblings:
            self.download_manager.cancel_download([other])
            other.cancel()
        self.events.publish(DownloadProgress(str(download.save_location), game_id, 0, "canceled"))
        self.config.remove_ongoing_download(game_id)
        self._restore_state(game_id)
        if getattr(download, "error", ""):
            game = self.store.get_game(game_id)
            name = game.name if game is not None else ""
            self.events.publish(Error(f"Failed to download {name}", download.error, game_id))

    def _restore_state(self, game_id: int) -> None:
        state = self._state(game_id)
        target = state.predownload_state or State.DOWNLOADABLE
        self.store.update_game_state(game_id, state=target, predownload_state=None, progress=0)
        self.events.publish(GameStateChanged(game_id, target))

    def cancel_download(self, game_id: int, download_id: str = "") -> bool:
        game = self._require_game(game_id)
        with self._lock:
            downloads = list(self._downloads.get(game_id, []))
        selected = [d for d in downloads if not download_id or str(d.save_location) == download_id]
        stranded = [
            d for d in self.store.downloads()
            if getattr(getattr(d, "game", None), "id", 0) == game_id
        ]
        if not selected and not stranded:
            return False
        if self.frontend is not None and not self.frontend.ask_question(
            f"Are you sure you want to cancel downloading {game.name}?"
        ):
            return False
        self.config.remove_ongoing_download(game_id)
        if selected:
            self.download_manager.cancel_download(selected)
        for download in selected:
            download.cancel()
            inventory_file = Path(download.save_location)
            if inventory_file.is_file() and inventory_file.suffix in (".exe", ".sh"):
                try:
                    InstallerInventory.from_file_system(str(inventory_file)).delete_files()
                except Exception:
                    LOGGER.warning("Could not clean partial installer", exc_info=True)
        # Drop the whole game's tracking even if the manager no longer knows about
        # it, so a row stranded on the downloads page can always be cleared.
        with self._lock:
            self._downloads.pop(game_id, None)
            self._inventories.pop(game_id, None)
        state = self._state(game_id)
        if state.state in (State.QUEUED, State.DOWNLOADING, State.UPDATING):
            self._restore_state(game_id)
        else:
            self.events.publish(GameStateChanged(game_id, state.state))
        return True

    def install_game(self, game_id: int, inventory=None, *, update: bool = False) -> bool:
        game = self._require_game(game_id)
        game.set_install_dir(self.config.install_dir)
        if inventory is None:
            inventory = self._inventories.get(game_id)
        if inventory is None:
            inventory = self._find_kept_inventory(game)
        if inventory is None:
            self.events.publish(
                Error("Failed to install", "The installer files could not be found", game_id)
            )
            return False
        if not getattr(inventory, "is_windows_installer", False):
            self.events.publish(
                Error("Failed to install", "Only Windows installers can be installed through UMU", game_id)
            )
            return False
        if not getattr(inventory, "item_id", 0):
            inventory.item_id = game.id
            inventory.save()
        target_state = State.UPDATING if update else State.INSTALLING
        self.transition(game_id, target_state)
        self.store.update_game_state(game_id, predownload_state=None, progress=0)

        def on_result(result):
            self._install_result(game_id, result, update=update)

        if self._has_capability("install"):
            _compat.call_compat(
                self.compatibility, "install", game=game, installer_inventory=inventory,
                result_callback=on_result, config=self.config,
            )
        else:
            from minigalaxy.installer import enqueue_game_install
            enqueue_game_install(
                result_callback=on_result, game=game, installer_inventory=inventory,
                config=self.config,
            )
        return True

    def _find_kept_inventory(self, game: Game):
        roots = (Path(self.config.install_dir) / "installer", download_root())
        names = dict.fromkeys((game.get_install_directory_name(), game.name))
        for root in roots:
            for name in names:
                inventory = _complete_kept_inventory(root / name)
                if inventory is not None:
                    return inventory
        return None

    def mark_kept_installers(self) -> None:
        """Expose already downloaded Windows installers as installable games."""
        for game in self.store.games():
            state = self._state(game.id)
            if state is None or game.is_installed():
                continue
            if state.state not in (State.DOWNLOADABLE, State.INSTALLABLE):
                continue
            if self._find_kept_inventory(game) is not None:
                self.transition(game.id, State.INSTALLABLE)
                self.set_installable(game.id, True)

    def _install_result(self, game_id: int, result, *, update: bool = False) -> None:
        game = self._require_game(game_id)
        result_type = getattr(getattr(result, "type", None), "name", str(getattr(result, "type", "")))
        reason = str(getattr(result, "reason", "") or "")
        if result_type in ("VERIFY_START", "VERIFY_PROGRESS"):
            if result_type == "VERIFY_START":
                self._verified_files[game_id] = 0
            else:
                self._verified_files[game_id] = self._verified_files.get(game_id, 0) + 1
            self.transition(game_id, State.VERIFYING, progress=0,
                            message=reason if result_type == "VERIFY_START" else "")
            self.events.publish(InstallProgress(game_id, 0, "verify", reason))
            return
        if result_type == "INSTALL_START":
            self.transition(game_id, State.UPDATING if update else State.INSTALLING)
            self.events.publish(InstallProgress(game_id, 0, "install", reason))
            return
        if result_type == "SUCCESS":
            self.config.remove_ongoing_download(game_id)
            if game.get_info(InfoKey.COMPAT):
                game.set_info(InfoKey.COMPAT, None)
            try:
                version = _compat.get_version(self.api, game)
                game.set_info(InfoKey.VERSION, version)
            except Exception:
                LOGGER.warning("Could not save installed version", exc_info=True)
            self._inventories.pop(game_id, None)
            self.transition(game_id, State.INSTALLED, progress=100)
            self.events.publish(InstallProgress(game_id, 100, "success", reason))
            if self.frontend is not None:
                self.frontend.show_notification(f"Finished installing {game.name}")
            self.check_for_updates(game_id)
            return
        if getattr(result, "installation_terminated", False):
            self.config.remove_ongoing_download(game_id)
            self._inventories.pop(game_id, None)
            self.events.publish(Error(f"Failed to install {game.name}", reason, game_id))
            self._restore_state(game_id)
            return
        self.events.publish(InstallProgress(game_id, 0, result_type.lower(), reason))

    def update_game(self, game_id: int) -> bool:
        return self.download_game(game_id, update=True)

    def uninstall_game(self, game_id: int) -> bool:
        game = self._require_game(game_id)
        if self.frontend is not None and not self.frontend.ask_question(
            f"Are you sure you want to uninstall {game.name}?"
        ):
            return False
        self._require_supported(game)
        self.transition(game_id, State.UNINSTALLING)
        try:
            if self._has_capability("uninstall"):
                _compat.call_compat(self.compatibility, "uninstall", game=game)
            else:
                from minigalaxy.installer import uninstall_game as legacy_uninstall
                legacy_uninstall(game)
        except Exception as error:
            self.events.publish(Error(f"Failed to uninstall {game.name}", str(error), game_id))
            self._restore_state(game_id)
            return False
        game.install_dir = ""
        self.transition(game_id, State.DOWNLOADABLE)
        if self.frontend is not None:
            self.frontend.show_notification(f"Uninstalled {game.name}")
        return True

    def launch_game(self, game_id: int) -> bool:
        game = self._require_game(game_id)
        try:
            self._require_supported(game)
            if self._has_capability("get_launch_commands"):
                commands = _compat.call_compat(
                    self.compatibility, "get_launch_commands", game=game
                ) or []
            else:
                from minigalaxy.launcher import get_execute_commands
                commands = get_execute_commands(game)
            if not commands:
                raise RuntimeError(f"No launch command found for {game.name}")
            command = self._choose_launch_command(game, commands)
            if self._has_capability("launch"):
                error = _compat.call_compat(
                    self.compatibility, "launch", game=game, execute_command=command
                ) or ""
            else:
                from minigalaxy.launcher import start_game
                error = start_game(
                    game=game,
                    execute_command=command,
                    on_exit=lambda info: self._on_game_exit(game_id, info),
                )
            if error:
                raise RuntimeError(str(error))
            return True
        except Exception as error:
            self.events.publish(Error(f"Failed to start {game.name}:", str(error), game_id))
            return False

    def _on_game_exit(self, game_id: int, info) -> None:
        """Report how a launched game ended.

        A game that dies shortly after starting never reaches the caller of launch_game,
        so this callback is the only place its failure can surface.
        """
        game = self.store.get_game(game_id)
        name = getattr(game, "name", "") or str(game_id)
        if info.returncode == 0:
            LOGGER.info("%s closed normally", name)
            return

        detail = (
            f"The game process exited with code {info.returncode} "
            f"after {info.elapsed:.0f} seconds."
        )
        tail = info.output_tail
        if tail:
            detail = f"{detail}\n\n{tail}"

        if info.elapsed < STARTUP_WINDOW_SECONDS and info.returncode > 0:
            LOGGER.warning("%s failed to start: %s", name, detail)
            self.events.publish(Error(f"{name} exited unexpectedly", detail, game_id))
            return

        # A negative code means the process was killed by a signal, which is usually the
        # user or the system stopping it on purpose, so it must not raise an alarm.
        LOGGER.warning("%s exited with code %s after %.0f seconds", name, info.returncode, info.elapsed)
        if self.frontend is not None:
            self.frontend.show_notification(f"{name} exited with code {info.returncode}")

    def _choose_launch_command(self, game: Game, commands):
        if len(commands) == 1:
            return commands[0]
        preferred = game.get_info(InfoKey.LAST_LAUNCH_OPTION)
        for command in commands:
            if str(getattr(command, "name", command)) == preferred:
                return command
        return commands[0]

    def check_for_updates(self, game_id: int) -> None:
        game = self._require_game(game_id)
        state = self._state(game_id)
        if not game.is_installed() or not game.id or state.state == State.UPDATING:
            return
        try:
            info = _compat.get_info(self.api, game)
            titles = tuple(
                str(dlc.get("title", ""))
                for dlc in info.get("expanded_dlcs", [])
                if dlc.get("is_installable") and dlc.get("id") in self._owned_ids()
            )
            self.store.update_game_state(game_id, dlc_titles=titles)
            if game.get_info(InfoKey.CHECK_UPDATES, True):
                version = _compat.get_version(self.api, game, gameinfo=info)
                if game.is_update_available(version):
                    self.transition(game_id, State.UPDATABLE)
        except ApiUnavailable as error:
            LOGGER.info("Update check for %s skipped: %s", game.name, error)
        except Exception:
            LOGGER.warning("Update check failed for %s", game.name, exc_info=True)

    def _owned_ids(self) -> set[int]:
        library = self.library_service
        return getattr(library, "owned_products_ids", set()) if library else set()

    def check_all_updates(self) -> None:
        for game_id, state in self._all_states():
            if state.state is not State.INSTALLED:
                continue
            if _compat.is_offline(self.api):
                LOGGER.info("Stopping update checks: GOG is not reachable")
                return
            self.check_for_updates(game_id)

    def resume_expected_downloads(self) -> None:
        current = list(getattr(self.config, "current_downloads", []))
        for game_id in current:
            if self.store.get_game(game_id) is None:
                continue
            if _compat.is_offline(self.api):
                LOGGER.info("Stopping download resume: GOG is not reachable")
                return
            self.download_game(game_id)

    def _all_states(self):
        ids = [view.game_id for view in self.store.snapshot().games]
        return [(game_id, self._state(game_id)) for game_id in ids if self._state(game_id)]

    def game_compat_runtime(self, game_id: int) -> tuple[str, str]:
        """Return the per-game (runtime, path) override; empty means "use the global one"."""
        return self._require_game(game_id).runtime_override()

    def set_game_compat_runtime(self, game_id: int, runtime: str, path: str = "") -> None:
        """Store a per-game runtime override, or clear it when both values are empty."""
        game = self._require_game(game_id)
        runtime = (runtime or "").strip()
        path = (path or "").strip()
        if runtime or path:
            self._validate_game_runtime(runtime, path)

        game.set_info(InfoKey.COMPAT_RUNTIME, runtime or None)
        game.set_info(InfoKey.COMPAT_RUNTIME_PATH, path or None)

        state = self._state(game_id)
        self.events.publish(GameStateChanged(game_id, state.state))

        if getattr(self.config, "create_applications_file", False):
            self._rewrite_applications_file(game)

    def game_wrapper_bypass(self, game_id: int) -> bool:
        """Whether this game launches with bundled dgVoodoo DLLs moved aside."""
        return bool(self._require_game(game_id).get_info(InfoKey.BYPASS_DGVOODOO))

    def set_game_wrapper_bypass(self, game_id: int, enabled: bool) -> None:
        """Store the dgVoodoo bypass flag.

        The install directory is reconciled on the next launch rather than here: knowing
        which directory holds the wrappers needs the resolved launch command, and
        building that does real work (umu checks, prefix preparation).
        """
        game = self._require_game(game_id)
        game.set_info(InfoKey.BYPASS_DGVOODOO, True if enabled else None)

        state = self._state(game_id)
        self.events.publish(GameStateChanged(game_id, state.state))

    def game_variables(self, game_id: int) -> str:
        """Return this game's extra environment assignments, or "" when it has none."""
        return str(self._require_game(game_id).get_info(InfoKey.VARIABLES) or "")

    def set_game_variables(self, game_id: int, variables: str) -> None:
        """Store extra environment variables, or clear them when the text is empty."""
        game = self._require_game(game_id)
        text = (variables or "").strip()
        if text:
            self._validate_variables(text)

        game.set_info(InfoKey.VARIABLES, text or None)

        state = self._state(game_id)
        self.events.publish(GameStateChanged(game_id, state.state))

        if getattr(self.config, "create_applications_file", False):
            self._rewrite_applications_file(game)

    def _validate_game_runtime(self, runtime: str, path: str) -> None:
        """Fail before writing an override that cannot be resolved."""
        from minigalaxy.compat.runtime import RuntimeSelection, resolve_runtime

        try:
            resolve_runtime(RuntimeSelection(runtime or "custom", path))
        except Exception as error:
            raise RuntimeError(str(error)) from error

    @staticmethod
    def _validate_variables(text: str) -> None:
        """Fail before storing text that `env` would read as a program name."""
        from minigalaxy.launch_command import parse_variables

        try:
            parse_variables(text)
        except ValueError as error:
            raise RuntimeError(str(error)) from error

    def _rewrite_applications_file(self, game) -> None:
        """Refresh the .desktop entry so a runtime change reaches the Exec line."""
        try:
            from minigalaxy.installer.core import create_applications_file

            create_applications_file(game, override=True)
        except Exception:
            LOGGER.exception("Could not rewrite the desktop entry for %s", game.name)

    def set_compat_runtime(self, name: str, path: str = "") -> None:
        self.config.compat_runtime = name
        if path:
            self.config.compat_runtime_path = path
        if self._has_capability("set_runtime"):
            _compat.call_compat(
                self.compatibility, "set_runtime", name=name, path=path
            )

    def wait_for_idle(self, timeout: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                pending = any(self._downloads.values())
            if not pending:
                return True
            time.sleep(0.02)
        return False


def _download_type(update: bool, dlc_title: str):
    from minigalaxy.download import DownloadType

    if dlc_title:
        return DownloadType.GAME_DLC
    return DownloadType.GAME_UPDATE if update else DownloadType.GAME
