"""Thread-safe event bus: worker threads publish, WebSocket clients receive.

Live watch and scan jobs run in background threads; FastAPI WebSockets live on
the asyncio loop. `publish()` may be called from any thread.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: dict[asyncio.Queue, str | None] = {}

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, session: str | None = None) -> asyncio.Queue:
        """A queue of events for one page; `session` is the page's signed-in session."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subscribers[queue] = session
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.pop(queue, None)

    def publish(self, event_type: str, /, only_session: str | None = None, **payload: Any) -> None:
        """Send `{"type": event_type, **payload}` to every subscriber (any thread), or only
        to the pages of `only_session`."""
        if self._loop is None or self._loop.is_closed():
            return
        event = {"type": event_type, **payload}
        self._loop.call_soon_threadsafe(self._fan_out, event, only_session)

    def _fan_out(self, event: dict, only_session: str | None = None) -> None:
        for queue, session in list(self._subscribers.items()):
            if only_session is not None and session != only_session:
                continue
            with contextlib.suppress(asyncio.QueueFull):  # a slow client drops events
                queue.put_nowait(event)
