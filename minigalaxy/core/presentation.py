"""Immutable view models handed to frontends."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from minigalaxy.core.state import State


class AuthStatus(Enum):
    UNKNOWN = auto()
    SIGNED_OUT = auto()
    AUTHENTICATING = auto()
    SIGNED_IN = auto()
    OFFLINE = auto()


@dataclass(frozen=True, slots=True)
class Filters:
    search: str = ""
    installed_only: bool = False
    categories: tuple[str, ...] = ()
    show_hidden: bool = False


@dataclass(frozen=True, slots=True)
class AuthInfo:
    status: AuthStatus = AuthStatus.UNKNOWN
    username: str = ""


@dataclass(frozen=True, slots=True)
class GameView:
    game_id: int
    name: str
    state: State
    progress: int = 0
    installed: bool = False
    installable: bool = False
    update_available: bool = False
    image_url: str = ""
    category: str = ""
    dlcs: tuple[str, ...] = ()
    hidden: bool = False
    message: str = ""


@dataclass(frozen=True, slots=True)
class DownloadView:
    download_id: str
    game_id: int
    name: str
    progress: int
    state: str
    save_location: str = ""
    error: str = ""


@dataclass(frozen=True, slots=True)
class StoreSnapshot:
    games: tuple[GameView, ...] = ()
    downloads: tuple[DownloadView, ...] = ()
    filters: Filters = Filters()
    auth: AuthInfo = AuthInfo()
    offline: bool = False
