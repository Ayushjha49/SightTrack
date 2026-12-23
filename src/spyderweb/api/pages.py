"""Which signed-in SightTrack pages are open now, so the server knows when nobody is watching.

Every open page keeps one events connection (the WebSocket), which only a signed-in session
can open and which is closed when the session ends. So the open connections are the open
signed-in pages: a page that is closed, signed out or whose session ended no longer counts,
whether or not it said goodbye. A refresh or a change of page closes and opens one within
a second or two, far shorter than the rule that uses this.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class OpenPages:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._open = 0
        self._nobody_since = clock()  # at start-up nobody has a page open yet

    def opened(self) -> None:
        with self._lock:
            self._open += 1

    def closed(self) -> None:
        with self._lock:
            self._open = max(0, self._open - 1)
            if self._open == 0:
                self._nobody_since = self._clock()

    @property
    def count(self) -> int:
        with self._lock:
            return self._open

    def nobody_for(self) -> float:
        """Seconds since the last signed-in page was closed (0 while one is open)."""
        with self._lock:
            return 0.0 if self._open else self._clock() - self._nobody_since
