"""Armed templates for live matching. A small matrix product, no index needed."""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

from spyderweb.types import Template


@dataclass(frozen=True)
class WatchMatch:
    template_id: str
    score: float


class Watchlist:
    """Thread-safe: the API arms/disarms while live sources match in other threads."""

    def __init__(self, templates: list[Template] | None = None):
        self._lock = threading.RLock()
        self._ids: list[str] = []
        self._matrix: np.ndarray | None = None  # (n, dim); dim set by the first template
        for template in templates or []:
            self.arm(template)

    def __len__(self) -> int:
        return len(self._ids)

    @property
    def armed_ids(self) -> list[str]:
        return list(self._ids)

    def arm(self, template: Template) -> None:
        """Start watching for a template (re-arming replaces the old vector)."""
        with self._lock:
            self._arm(template)

    def _arm(self, template: Template) -> None:
        self.disarm(template.template_id)
        row = template.vector.astype(np.float32).reshape(1, -1)
        if self._matrix is not None and self._matrix.shape[1] != row.shape[1]:
            raise ValueError("All armed templates must come from the same recognition model")
        self._ids.append(template.template_id)
        self._matrix = row if self._matrix is None else np.vstack([self._matrix, row])

    def clear(self) -> None:
        with self._lock:
            self._ids, self._matrix = [], None

    def disarm(self, template_id: str) -> None:
        with self._lock:
            self._disarm(template_id)

    def _disarm(self, template_id: str) -> None:
        if template_id in self._ids and self._matrix is not None:
            i = self._ids.index(template_id)
            self._ids.pop(i)
            self._matrix = np.delete(self._matrix, i, axis=0) if self._ids else None

    def best_match(self, embedding: np.ndarray) -> WatchMatch | None:
        """The closest armed template, whatever its score; None if nothing is armed."""
        with self._lock:
            if not self._ids or self._matrix is None:
                return None
            scores = self._matrix @ embedding.astype(np.float32)
            i = int(np.argmax(scores))
            return WatchMatch(self._ids[i], float(scores[i]))
