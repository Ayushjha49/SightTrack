"""Keep SightTrack's data private to the person running it.

The data folder is 0700 and every file in it 0600: the database and its copies, people's
photos, sightings, recordings and the cache. New files get these permissions from the moment
they are created, because the process runs with a private umask (077); files and folders
made before are fixed at start-up.
"""

from __future__ import annotations

import contextlib
import os
import stat
from pathlib import Path

from spyderweb.config import Settings

PRIVATE_UMASK = 0o077
FOLDER_MODE = 0o700
FILE_MODE = 0o600


def use_private_umask() -> None:
    """Every file and folder this process creates from now on is private to its owner."""
    os.umask(PRIVATE_UMASK)


def _fix(path: Path, mode: int) -> None:
    with contextlib.suppress(FileNotFoundError):  # a file may vanish while we walk
        if stat.S_IMODE(path.lstat().st_mode) != mode:
            path.chmod(mode)


def make_tree_private(folder: Path) -> None:
    """The folder and every folder in it 0700, every file 0600. Links are left alone."""
    if not folder.is_dir() or folder.is_symlink():
        return
    _fix(folder, FOLDER_MODE)
    for root, dirs, files in os.walk(folder):
        for name in dirs:
            child = Path(root) / name
            if not child.is_symlink():
                _fix(child, FOLDER_MODE)
        for name in files:
            child = Path(root) / name
            if not child.is_symlink():
                _fix(child, FILE_MODE)


def private_paths(settings: Settings) -> list[Path]:
    """Folders whose whole contents are SightTrack's data (the data folder and the cache)."""
    paths = settings.paths
    return [paths.resolve(paths.data_dir), paths.resolve(paths.index_cache_dir)]


def make_data_private(settings: Settings) -> None:
    """Fix the permissions of data saved before (at start-up). Creates the data folder.

    The database may be configured outside the data folder: then the database file, its
    journal files and the copies made before upgrades are fixed, not the folder around it.
    """
    data_dir = settings.paths.resolve(settings.paths.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    for folder in private_paths(settings):
        make_tree_private(folder)
    database = settings.paths.resolve(settings.paths.database)
    if not database.resolve().is_relative_to(data_dir.resolve()) and database.parent.is_dir():
        for file in database.parent.glob(f"{database.stem}*"):
            if file.is_file() and not file.is_symlink():
                _fix(file, FILE_MODE)


def write_private_file(path: Path, data: bytes) -> None:
    """Write a whole file at once: to a temporary file beside it (0600 from the start),
    then swapped in, so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.unlink(missing_ok=True)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, FILE_MODE)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
