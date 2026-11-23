"""Thread-safe core state with replayable immutable snapshots."""

from __future__ import annotations

import threading
import zlib
from dataclasses import replace
from typing import Iterable

from minigalaxy.game import Game, InfoKey

from minigalaxy.core.presentation import AuthInfo, DownloadView, Filters, GameView, StoreSnapshot
from minigalaxy.core.state import GameState


def game_key(game: Game) -> int:
    """Stable key for games whose local metadata has no GOG id yet."""
    if game.id:
        return int(game.id)
    return -zlib.crc32(game.name.encode("utf-8"))


class ApplicationStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._games: dict[int, Game] = {}
        self._states: dict[int, GameState] = {}
        self._downloads: dict[str, object] = {}
        self._filters = Filters()
        self._auth = AuthInfo()
        self._offline = False

    def set_games(self, games: Iterable[Game]) -> None:
        with self._lock:
            self._games = {}
            self._states = {}
            for game in games:
                key = game_key(game)
                self._games[key] = game
                self._states[key] = self._states.get(
                    key, GameState(game_id=key, state=_initial_state(game))
                )

    def upsert_game(self, game: Game) -> None:
        with self._lock:
            key = game_key(game)
            self._games[key] = game
            self._states.setdefault(key, GameState(game_id=key, state=_initial_state(game)))

    def remove_game(self, game_id: int) -> None:
        with self._lock:
            self._games.pop(game_id, None)
            self._states.pop(game_id, None)

    def get_game(self, game_id: int) -> Game | None:
        with self._lock:
            return self._games.get(game_id)

    def games(self) -> tuple[Game, ...]:
        with self._lock:
            return tuple(self._games.values())

    def get_game_state(self, game_id: int) -> GameState | None:
        with self._lock:
            return self._states.get(game_id)

    def set_game_state(self, state: GameState) -> None:
        with self._lock:
            self._states[state.game_id] = state

    def update_game_state(self, game_id: int, **changes) -> GameState | None:
        with self._lock:
            current = self._states.get(game_id)
            if current is None:
                return None
            updated = replace(current, **changes)
            self._states[game_id] = updated
            return updated

    def set_download(self, download: object) -> None:
        key = str(getattr(download, "save_location", id(download)))
        with self._lock:
            self._downloads[key] = download

    def remove_download(self, download: object) -> None:
        key = str(getattr(download, "save_location", id(download)))
        with self._lock:
            self._downloads.pop(key, None)

    def clear_downloads(self) -> None:
        with self._lock:
            self._downloads.clear()

    def set_filters(self, **changes) -> Filters:
        with self._lock:
            self._filters = replace(self._filters, **changes)
            return self._filters

    def set_auth(self, auth: AuthInfo) -> None:
        with self._lock:
            self._auth = auth

    def set_offline(self, offline: bool) -> None:
        with self._lock:
            self._offline = offline

    def snapshot(self) -> StoreSnapshot:
        with self._lock:
            views = []
            for key, game in self._games.items():
                state = self._states.get(key, GameState(game_id=key))
                views.append(
                    GameView(
                        game_id=key,
                        name=game.name,
                        state=state.state,
                        progress=state.progress,
                        installed=game.is_installed(),
                        installable=state.installable,
                        update_available=state.update_available,
                        image_url=game.image_url,
                        category=game.category,
                        dlcs=tuple(
                            dlc.get("title", "") if isinstance(dlc, dict) else str(dlc)
                            for dlc in game.dlcs
                        ),
                        hidden=bool(game.get_info(InfoKey.HIDE_GAME)),
                        message=state.message,
                    )
                )
            views.sort(key=lambda view: (view.name.lower(), view.game_id))
            downloads = tuple(
                DownloadView(
                    download_id=str(getattr(download, "save_location", key)),
                    game_id=_download_game_id(download),
                    name=getattr(download, "filename", lambda: key)(),
                    progress=int(getattr(download, "current_progress", 0) or 0),
                    state=str(getattr(download, "cancel_reason", "") or "active"),
                    save_location=str(getattr(download, "save_location", "")),
                )
                for key, download in self._downloads.items()
            )
            return StoreSnapshot(
                games=tuple(views),
                downloads=downloads,
                filters=self._filters,
                auth=self._auth,
                offline=self._offline,
            )


def _download_game_id(download: object) -> int:
    game = getattr(download, "game", None)
    return game.id if game is not None and getattr(game, "id", 0) else 0


def _initial_state(game: Game):
    from minigalaxy.core.state import State

    return State.INSTALLED if game.is_installed() else State.DOWNLOADABLE
