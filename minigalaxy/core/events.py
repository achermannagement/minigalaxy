"""Immutable events and a non-blocking, thread-safe event bus."""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from minigalaxy.entity.state import State

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Event:
    occurred_at: float = field(default_factory=time.time, kw_only=True)


@dataclass(frozen=True, slots=True)
class LibraryLoading(Event):
    reason: str = ""


@dataclass(frozen=True, slots=True)
class LibraryUpdated(Event):
    game_ids: tuple[int, ...] = ()
    offline: bool = False


@dataclass(frozen=True, slots=True)
class GameStateChanged(Event):
    game_id: int
    state: State
    progress: int = 0
    dlc_title: str = ""


@dataclass(frozen=True, slots=True)
class DownloadProgress(Event):
    download_id: str
    game_id: int = 0
    progress: int = 0
    state: str = ""


@dataclass(frozen=True, slots=True)
class InstallProgress(Event):
    game_id: int
    progress: int = 0
    stage: str = ""
    message: str = ""


@dataclass(frozen=True, slots=True)
class LoginRequired(Event):
    auth_url: str
    redirect_url: str = ""


@dataclass(frozen=True, slots=True)
class LoginCompleted(Event):
    username: str = ""
    success: bool = True


@dataclass(frozen=True, slots=True)
class MigrationFinished(Event):
    report: object = None
    message: str = ""


@dataclass(frozen=True, slots=True)
class Error(Event):
    message: str
    detail: str = ""
    game_id: int | None = None


EventHandler = Callable[[Event], None]


@dataclass(frozen=True, slots=True)
class Subscription:
    event_type: type[Event]
    handler: EventHandler
    token: int


class EventBus:
    """Dispatch events on a dedicated daemon thread.

    Publishers only hand events to a queue; handlers may be slow or may marshal
    delivery to a frontend main loop without holding up the publisher.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handlers: dict[type[Event], dict[int, EventHandler]] = {}
        self._queue: queue.Queue[tuple[Event, tuple[EventHandler, ...]] | None] = queue.Queue()
        self._next_token = 0
        self._closed = False
        self._dispatching = False
        self._worker: threading.Thread | None = None

    def subscribe(self, event_type: type[Event], handler: EventHandler) -> Subscription:
        if not isinstance(event_type, type) or not issubclass(event_type, Event):
            raise TypeError("event_type must be an Event class")
        if not callable(handler):
            raise TypeError("handler must be callable")
        with self._lock:
            if self._closed:
                raise RuntimeError("event bus is closed")
            self._next_token += 1
            token = self._next_token
            self._handlers.setdefault(event_type, {})[token] = handler
            if self._worker is None:
                self._worker = threading.Thread(
                    target=self._dispatch_loop, name="core-event-bus", daemon=True
                )
                self._worker.start()
        return Subscription(event_type, handler, token)

    def unsubscribe(self, subscription_or_type, handler: EventHandler | None = None) -> bool:
        with self._lock:
            if isinstance(subscription_or_type, Subscription):
                event_type = subscription_or_type.event_type
                token = subscription_or_type.token
            else:
                event_type = subscription_or_type
                token = None
            handlers = self._handlers.get(event_type)
            if not handlers:
                return False
            if token is not None:
                removed = handlers.pop(token, None)
                if removed is None:
                    return False
            else:
                tokens = [key for key, value in handlers.items() if handler is None or value == handler]
                if not tokens:
                    return False
                for key in tokens:
                    del handlers[key]
            return True

    def publish(self, event: Event) -> None:
        if not isinstance(event, Event):
            raise TypeError("event must be an Event instance")
        with self._lock:
            if self._closed:
                return
            handlers = tuple(
                handler
                for event_type, type_handlers in self._handlers.items()
                if isinstance(event, event_type)
                for handler in type_handlers.values()
            )
            self._queue.put_nowait((event, handlers))

    def wait_for_idle(self, timeout: float = 5.0) -> bool:
        """Test/lifecycle helper: wait until queued events have been dispatched."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._queue.unfinished_tasks == 0:
                return True
            time.sleep(0.005)
        return False

    def close(self, drain: bool = True) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._handlers.clear()
            worker = self._worker
            self._worker = None
        if worker is None:
            return
        if drain:
            self.wait_for_idle()
        self._queue.put_nowait(None)
        worker.join(timeout=2.0)

    def _dispatch_loop(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is None:
                    return
                event, handlers = item
                with self._lock:
                    self._dispatching = True
                try:
                    for handler in handlers:
                        try:
                            handler(event)
                        except Exception:
                            LOGGER.exception("Event handler failed for %s", type(event).__name__)
                finally:
                    with self._lock:
                        self._dispatching = False
            finally:
                self._queue.task_done()
