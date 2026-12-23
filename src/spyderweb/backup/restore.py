"""Restoring a backup, from the command line, with the server stopped.

Nothing changes until the whole file has been checked with the password. Then everything is
unpacked into a new folder beside the data folder, the photo paths are fixed if the data
folder is somewhere else now, and every session is ended. Only when all of that has worked
are the folders swapped; the old data folder is kept beside the new one.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tarfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

from spyderweb.backup.format import (
    DAMAGED,
    BackupError,
    ChunkReader,
    decrypted_chunks,
    open_private_key,
    read_header,
)
from spyderweb.config import Settings
from spyderweb.storage.db import SCHEMA_VERSION
from spyderweb.storage.inuse import data_folder_in_use
from spyderweb.storage.private import make_tree_private

SERVER_RUNNING = "SightTrack is running. Stop it first (Ctrl+C where it runs), then restore again."
NEWER_DATA = (
    "This backup was made by a newer version of SightTrack (data version {found}; this one "
    "reads up to {known}). Update SightTrack first."
)
CLI_OPERATOR = "(command line)"


@dataclass
class Restored:
    data_dir: Path
    kept: Path | None
    made_at: str
    files: int
    moved: bool
    kept_in_git: Path | None = None  # the Git folder the kept folder sits in, unignored


def unignored_in_git(path: Path) -> Path | None:
    """The Git folder `path` is inside, if Git would offer to commit it. The project's
    .gitignore covers the usual names (data/ and data-before-restore-*/ at the top); a data
    folder with another name inside a Git folder isn't covered, and holds private data."""
    top = next((p for p in (path, *path.parents) if (p / ".git").exists()), None)
    if top is None:
        return None
    try:
        checked = subprocess.run(
            ["git", "-C", str(top), "check-ignore", "-q", str(path)],  # noqa: S607
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return top  # can't tell: warn
    return None if checked.returncode == 0 else top


def _safe_member(member: tarfile.TarInfo) -> PurePosixPath:
    """Only plain files with plain names inside the backup's own folders."""
    name = PurePosixPath(member.name)
    if (
        not member.isfile()
        or name.is_absolute()
        or ".." in name.parts
        or not name.parts
        or (name.parts[0] != "data" and name.as_posix() != "calibration.json")
    ):
        raise BackupError(DAMAGED)
    return name


def _open(path: Path, password: str):
    source = open(path, "rb")  # noqa: SIM115 - closed by the caller
    try:
        header, header_hash = read_header(source)
        private = open_private_key(header.get("keys", {}), password)
    except BaseException:
        source.close()
        raise
    return source, header, header_hash, private


def check_backup(path: Path, password: str) -> dict:
    """Read the whole backup and check every part of it. Returns its header."""
    source, header, header_hash, private = _open(path, password)
    with source:
        found = header.get("schema_version")
        if not isinstance(found, int):
            raise BackupError(DAMAGED)
        if found > SCHEMA_VERSION:
            raise BackupError(NEWER_DATA.format(found=found, known=SCHEMA_VERSION))
        reader = ChunkReader(decrypted_chunks(source, header, header_hash, private))
        try:
            with tarfile.open(fileobj=reader, mode="r|") as tar:
                for member in tar:
                    _safe_member(member)
                    tar.extractfile(member).read()
            reader.drain()
        except tarfile.TarError:
            raise BackupError(DAMAGED) from None
    return header


def _unpack(path: Path, password: str, into: Path, calibration_to: Path) -> int:
    source, header, header_hash, private = _open(path, password)
    count = 0
    with source:
        reader = ChunkReader(decrypted_chunks(source, header, header_hash, private))
        try:
            with tarfile.open(fileobj=reader, mode="r|") as tar:
                for member in tar:
                    name = _safe_member(member)
                    if name.as_posix() == "calibration.json":
                        target = calibration_to
                    else:
                        target = into.joinpath(*name.parts[1:])
                        if not target.resolve().is_relative_to(into.resolve()):
                            raise BackupError(DAMAGED)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "wb") as out:
                        shutil.copyfileobj(tar.extractfile(member), out)
                    os.utime(target, (member.mtime, member.mtime))
                    count += 1
            reader.drain()
        except tarfile.TarError:
            raise BackupError(DAMAGED) from None
    return count


def _moved(text: str | None, old: str, new: str) -> str | None:
    if text and (text == old or text.startswith(old + os.sep)):
        return new + text[len(old) :]
    return text


def _fix_database(database: Path, old_dir: str, new_dir: str, made_at: str, name: str) -> None:
    """Photo paths for the new place, every session ended, and the restore in the log."""
    conn = sqlite3.connect(database)
    try:
        with conn:
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if old_dir != new_dir:
                for table, column in (
                    ("subject_photos", "path"),
                    ("alerts", "evidence_dir"),
                    ("recordings", "path"),
                ):
                    if table not in tables:
                        continue
                    rows = conn.execute(f"SELECT rowid, {column} FROM {table}").fetchall()  # noqa: S608
                    for rowid, value in rows:
                        fixed = _moved(value, old_dir, new_dir)
                        if fixed != value:
                            conn.execute(
                                f"UPDATE {table} SET {column} = ? WHERE rowid = ?",  # noqa: S608
                                (fixed, rowid),
                            )
                for rowid, photos in conn.execute("SELECT rowid, photos FROM subjects").fetchall():
                    listed = json.loads(photos or "[]")
                    fixed = [_moved(p, old_dir, new_dir) for p in listed]
                    if fixed != listed:
                        conn.execute(
                            "UPDATE subjects SET photos = ? WHERE rowid = ?",
                            (json.dumps(fixed), rowid),
                        )
            if "sessions" in tables:
                conn.execute("DELETE FROM sessions")  # everyone signs in again
            conn.execute(
                "INSERT INTO audit (time, operator, action, subject, outcome)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    datetime.now().isoformat(timespec="seconds"),
                    CLI_OPERATOR,
                    "Restore backup",
                    "—",
                    f"{name} · made {made_at}",
                ),
            )
    finally:
        conn.close()


def restore(settings: Settings, backup: Path, password: str) -> Restored:
    data_dir = settings.paths.resolve(settings.paths.data_dir).resolve()
    database = settings.paths.resolve(settings.paths.database).resolve()
    if not database.is_relative_to(data_dir):
        raise BackupError(
            "The database is kept outside the data folder, which restore doesn’t support."
        )
    calibration = settings.paths.resolve(settings.paths.calibration_file).resolve()
    if data_dir.exists() and data_folder_in_use(data_dir):
        raise BackupError(SERVER_RUNNING)
    backup = backup.expanduser().resolve()
    if not backup.is_file():
        raise BackupError(f"There is no file at {backup}.")

    header = check_backup(backup, password)  # the whole file and the password, first

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    data_dir.parent.mkdir(parents=True, exist_ok=True)
    for old in data_dir.parent.glob(f".{data_dir.name}.restoring-*"):  # an earlier try
        shutil.rmtree(old, ignore_errors=True)
    new = data_dir.parent / f".{data_dir.name}.restoring-{stamp}"
    new.mkdir(mode=0o700)
    calibration_inside = calibration.is_relative_to(data_dir)
    calibration_to = (
        new / calibration.relative_to(data_dir)
        if calibration_inside
        else new / ".calibration-from-backup.json"
    )
    try:
        files = _unpack(backup, password, new, calibration_to)
        restored_db = new / database.relative_to(data_dir)
        if not restored_db.is_file():
            raise BackupError(DAMAGED)
        old_dir = str(header.get("data_dir") or data_dir)
        _fix_database(restored_db, old_dir, str(data_dir), str(header.get("made_at")), backup.name)
        make_tree_private(new)
    except BaseException:
        shutil.rmtree(new, ignore_errors=True)  # nothing changed
        raise

    # All is well: swap. The old data folder stays beside the new one.
    kept = None
    if data_dir.exists():
        kept = data_dir.parent / f"{data_dir.name}-before-restore-{stamp}"
        os.rename(data_dir, kept)
    os.rename(new, data_dir)
    if not calibration_inside:
        from_backup = data_dir / ".calibration-from-backup.json"
        if from_backup.exists():
            if calibration.exists():
                os.rename(
                    calibration, calibration.with_name(f"{calibration.name}.before-restore-{stamp}")
                )
            calibration.parent.mkdir(parents=True, exist_ok=True)
            os.rename(from_backup, calibration)
    return Restored(
        data_dir,
        kept,
        str(header.get("made_at")),
        files,
        header.get("data_dir") != str(data_dir),
        unignored_in_git(kept) if kept else None,
    )
