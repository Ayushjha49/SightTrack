"""Whether a SightTrack server is using a data folder.

A running server holds a shared lock on a small file in its data folder. A restore needs
the folder to itself, so it asks for the lock alone and refuses when it can't have it. The
lock goes away with the process, so a server that crashed never blocks a restore.
"""

from __future__ import annotations

import os
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: no check
    fcntl = None

LOCK_NAME = "server.lock"


def hold_data_folder(data_dir: Path) -> int | None:
    """Called by the server at start-up. Returns the open lock, to be released at the end."""
    if fcntl is None:
        return None
    fd = os.open(data_dir / LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_SH)
    return fd


def release_data_folder(fd: int | None) -> None:
    if fd is not None:
        os.close(fd)


def data_folder_in_use(data_dir: Path) -> bool:
    lock = data_dir / LOCK_NAME
    if fcntl is None or not lock.exists():
        return False
    fd = os.open(lock, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(fd)
    return False
