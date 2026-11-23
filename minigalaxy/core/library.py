"""Library synchronisation and local install scanning, independent of any UI."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Iterable

from minigalaxy import Platform
from minigalaxy.constants import IGNORE_GAME_IDS
from minigalaxy.game import Game

from minigalaxy.core import _compat
from minigalaxy.core.events import Error, EventBus, LibraryLoading, LibraryUpdated
from minigalaxy.core.presentation import Filters, GameView
from minigalaxy.core.state import State
from minigalaxy.core.store import ApplicationStore, game_key

LOGGER = logging.getLogger(__name__)


def categories_file() -> Path:
    try:
        from minigalaxy import xdg
        return Path(xdg.categories_file())
    except ImportError:
        from minigalaxy.paths import CATEGORIES_FILE_PATH
        return Path(CATEGORIES_FILE_PATH)


def read_categories(path: Path | None = None) -> dict[str, str]:
    path = path or categories_file()
    if not path.is_file():
        return {}
    try:
        with path.open("r", encoding="utf-8") as file:
            return json.load(file) or {}
    except (OSError, ValueError):
        LOGGER.warning("Could not read categories from %s", path, exc_info=True)
        return {}


def write_categories(categories: dict[str, str], path: Path | None = None) -> None:
    if not categories:
        return
    path = path or categories_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and read_categories(path) == categories:
            return
        with path.open("w", encoding="utf-8") as file:
            json.dump(categories, file)
    except OSError:
        LOGGER.warning("Could not save categories to %s", path, exc_info=True)


def scan_installed_games(install_dir: str | os.PathLike, path: Path | None = None) -> list[Game]:
    """Rebuild the local game list from gameinfo and GOG info files."""
    categories = read_categories(path)
    root = Path(install_dir)
    root.mkdir(parents=True, exist_ok=True)
    games: list[Game] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        gameinfo = directory / "gameinfo"
        if gameinfo.is_file():
            lines = gameinfo.read_text(encoding="utf-8", errors="replace").splitlines()
            name = lines[0].strip() if lines else directory.name
            try:
                game_id = int(lines[4].strip()) if len(lines) > 4 and lines[4].strip() else 0
            except ValueError:
                game_id = 0
            games.append(
                Game(name=name, game_id=game_id, install_dir=str(directory),
                     platform=Platform.WINDOWS, category=categories.get(name, ""))
            )
            continue
        for info_file in sorted(directory.glob("goggame-*.info")):
            try:
                info = json.loads(info_file.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            if not info.get("playTasks"):
                continue
            name = info["name"]
            games.append(
                Game(name=name, game_id=int(info["gameId"]), install_dir=str(directory),
                     platform=Platform.WINDOWS, category=categories.get(name, ""))
            )
    return games


def matches_filters(view: GameView, filters: Filters) -> bool:
    if filters.search and filters.search.lower() not in view.name.lower():
        return False
    if filters.installed_only and view.state in (State.DOWNLOADABLE, State.INSTALLABLE):
        return False
    if filters.categories and view.category not in filters.categories:
        return False
    if not filters.show_hidden and view.hidden:
        return False
    return True


class LibraryService:
    def __init__(self, config, api, event_bus: EventBus, store: ApplicationStore,
                 game_service=None) -> None:
        self.config = config
        self.api = api
        self.events = event_bus
        self.store = store
        self.game_service = game_service
        self.offline = False
        self.owned_products_ids: set[int] = set()

    def refresh(self) -> tuple[GameView, ...]:
        """Sync local installs and GOG pages into the store."""
        self.events.publish(LibraryLoading("library"))
        try:
            self.owned_products_ids = set(_compat.get_owned_products_ids(self.api))
            games = scan_installed_games(self.config.install_dir)
            self.config.start_batch_edit()
            for game in games:
                self.config.remove_ongoing_download(game.id)
            self.config.save()

            categories: dict[str, str] = {}
            page = 1
            while True:
                remote, error, last_page = _compat.get_library_page(self.api, page)
                if error:
                    self.offline = True
                    self.store.set_offline(True)
                    self.events.publish(Error("Failed to retrieve library", str(error)))
                    break
                self.offline = False
                self.store.set_offline(False)
                self._merge(games, remote, categories)
                self.store.set_games(games)
                self.events.publish(
                    LibraryUpdated(tuple(game_key(game) for game in games), offline=False)
                )
                page += 1
                if last_page:
                    break
            write_categories(categories)
            self.events.publish(
                LibraryUpdated(tuple(game_key(game) for game in games), offline=self.offline)
            )
            if self.game_service is not None:
                self.game_service.mark_kept_installers()
                self.game_service.check_all_updates()
                self.game_service.resume_expected_downloads()
            return self.store.snapshot().games
        except Exception as error:
            LOGGER.warning("Library refresh failed", exc_info=True)
            self.events.publish(Error("Failed to retrieve library", str(error)))
            return self.store.snapshot().games

    def _merge(self, games: list[Game], remote: Iterable[Game], categories: dict[str, str]) -> None:
        for api_game in remote:
            if api_game.id in IGNORE_GAME_IDS:
                continue
            if api_game.category:
                categories[api_game.name] = api_game.category
            local = next((game for game in games if game == api_game), None)
            if local is None:
                games.append(api_game)
            elif local is not api_game:
                local.update_from_other(api_game)

    def set_filters(self, *, search: str | None = None, installed_only: bool | None = None,
                    categories: tuple[str, ...] | None = None,
                    show_hidden: bool | None = None) -> Filters:
        changes = {}
        if search is not None:
            changes["search"] = search
        if installed_only is not None:
            changes["installed_only"] = installed_only
            self.config.installed_filter = installed_only
        if categories is not None:
            changes["categories"] = tuple(categories)
        if show_hidden is not None:
            changes["show_hidden"] = show_hidden
        filters = self.store.set_filters(**changes)
        self.events.publish(
            LibraryUpdated(tuple(view.game_id for view in self.store.snapshot().games), self.offline)
        )
        return filters

    def reset(self) -> None:
        self.owned_products_ids = set()
        self.store.set_games([])
        self.refresh()
