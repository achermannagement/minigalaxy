"""Per-game lifecycle state kept in the core, keyed by game id."""

from __future__ import annotations

from dataclasses import dataclass

from minigalaxy.entity.state import State

__all__ = ["State", "GameState"]


@dataclass(frozen=True, slots=True)
class GameState:
    game_id: int
    state: State = State.DOWNLOADABLE
    progress: int = 0
    message: str = ""
    dlc_titles: tuple[str, ...] = ()
    update_available: bool = False
    installable: bool = False
    predownload_state: State | None = None
    error: str = ""
