"""Lock on the video index cache, shared by searches and clean-up.

Searches hold it shared while they load or save an index; clean-up holds it exclusive
while it deletes caches, so it never removes an index that is being read or written.
It is a file lock, so it also works between the server and a separate `spyderweb gc`.
Indexing itself (which can take minutes) runs without the lock.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: fall back to a lock inside this process
    fcntl = None

_fallback = threading.Lock()


def lock_path(cache_dir: Path) -> Path:
    """Next to the cache folder (data/cache/indexes.lock), so the folder holds only indexes."""
    return cache_dir.with_name(cache_dir.name + ".lock")


@contextmanager
def index_cache_lock(cache_dir: Path, exclusive: bool = False) -> Iterator[None]:
    if fcntl is None:
        with _fallback:
            yield
        return
    lock_file = lock_path(cache_dir)
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_file, "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
