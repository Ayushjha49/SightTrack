"""Making encrypted backups: by hand ("Back up now") and once a day by themselves.

One backup is one encrypted file holding the database (copied with SQLite's backup function,
in memory), people's photos, sighting photos, camera addresses, the Settings-page choices,
the calibration file and these backup settings. Recorded videos and the prepared-video cache
are left out. Nothing unencrypted is ever written outside the data folder: the file is
encrypted as it is written, under a temporary name, and renamed once complete; an
unfinished file (also after a crash) is deleted. The newest 7 are kept; only files this app
made are ever deleted. Backups run in their own thread, so cameras and alerts go on.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import tarfile
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from spyderweb import __version__
from spyderweb.backup.format import MAGIC, BackupError, EncryptingWriter, new_keys
from spyderweb.config import Settings
from spyderweb.storage.private import write_private_file

logger = logging.getLogger(__name__)

CONFIG_NAME = "backup.json"
KEEP = 7
EVERY = timedelta(days=1)
WARN_AFTER = timedelta(days=3)
RETRY_AFTER = timedelta(hours=1)  # after a failed automatic backup
CHECK_S = 600.0  # how often the daily backup checks whether one is due
PASSWORD_MIN = 10
SUFFIX = ".sightbackup"
NAME = re.compile(r"^sighttrack-backup-\d{8}-\d{6}(-\d+)?" + re.escape(SUFFIX) + "$")
PARTIAL = re.compile(r"^\.sighttrack-backup-\d{8}-\d{6}(-\d+)?\.partial$")
FOLDERS = ("subjects", "evidence")  # people's photos and sighting photos
FILES = ("camera-addresses.json", "settings.json", CONFIG_NAME)
LEFT_OUT = "Recorded videos and the prepared-video cache are not in backups."


def _now() -> datetime:
    return datetime.now().astimezone()


def _iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def _parse(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def size_words(size: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{size} {unit}" if unit == "bytes" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size} bytes"


def made_by_us(path: Path) -> bool:
    """A backup file this app made: its name and its first bytes say so."""
    if not path.is_file() or path.is_symlink() or not NAME.match(path.name):
        return False
    try:
        with open(path, "rb") as file:
            return file.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def filevault_status() -> str:
    """ "on", "off" or "unknown", from macOS's `fdesetup status`."""
    if sys.platform != "darwin":
        return "unknown"
    try:
        out = subprocess.run(
            ["/usr/bin/fdesetup", "status"], capture_output=True, text=True, timeout=5, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if "FileVault is On" in out:
        return "on"
    if "FileVault is Off" in out:
        return "off"
    return "unknown"


class Backups:
    def __init__(
        self,
        settings: Settings,
        snapshot_database: Callable[[], bytes],
        schema_version: int,
        log: Callable[[str, str, str, str], None],
    ) -> None:
        self.settings = settings
        self.data_dir = settings.paths.resolve(settings.paths.data_dir)
        self.config_path = self.data_dir / CONFIG_NAME
        self._snapshot_database = snapshot_database
        self._schema_version = schema_version
        self._log = log
        self._lock = threading.Lock()  # one backup at a time
        self._config_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._daily: threading.Thread | None = None
        self.clock: Callable[[], datetime] = _now

    # Settings -------------------------------------------------------------------------

    def config(self) -> dict | None:
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return None
        return data if isinstance(data, dict) and data.get("folder") else None

    def _save(self, config: dict) -> None:
        write_private_file(self.config_path, json.dumps(config, indent=2).encode())

    def _update(self, **changes) -> None:
        with self._config_lock:
            config = self.config()
            if config is not None:
                self._save({**config, **changes})

    def check_folder(self, folder: str) -> Path:
        text = folder.strip()
        if not text:
            raise BackupError("Choose a folder for the backups.")
        path = Path(text).expanduser()
        if not path.is_absolute():
            raise BackupError("Give the whole folder path, starting with /.")
        path = path.resolve()
        data = self.data_dir.resolve()
        if path == data or path.is_relative_to(data):
            raise BackupError(
                "That folder is inside SightTrack’s data folder, so a backup would be lost with "
                "the data. Choose a folder somewhere else, ideally on another drive."
            )
        if not path.is_dir():
            raise BackupError(f"There is no folder at {path}. Is the drive connected?")
        if not os.access(path, os.W_OK | os.X_OK):
            raise BackupError(f"SightTrack can’t save files in {path}.")
        return path

    def enable(self, folder: str, password: str, by: str) -> dict:
        """Start backing up to `folder`, with a new backup password. The password itself is
        never saved: only a new public key, and the private key sealed with the password."""
        path = self.check_folder(folder)
        if len(password) < PASSWORD_MIN:
            raise BackupError(f"Use a backup password of at least {PASSWORD_MIN} characters.")
        if len(password) > 200:
            raise BackupError("Use a backup password of at most 200 characters.")
        keys = new_keys(password)
        with self._config_lock:
            self._save(
                {
                    "folder": str(path),
                    "keys": keys,
                    "enabled_at": _iso(self.clock()),
                    "enabled_by": by,
                    "last_success": None,
                    "last_failure": None,
                }
            )
        self._log(by, "Enable backups", "—", str(path))
        return self.status()

    # Status ---------------------------------------------------------------------------

    def files(self) -> list[Path]:
        config = self.config()
        if config is None:
            return []
        folder = Path(config["folder"])
        try:
            found = [p for p in folder.iterdir() if made_by_us(p)]
        except OSError:
            return []
        return sorted(found, key=lambda p: p.name)

    def warning(self, config: dict | None) -> str | None:
        """What owners see on Today: a failed last backup, or none in three days."""
        if config is None:
            return None
        success, failure = config.get("last_success"), config.get("last_failure")
        if failure:  # a backup that works clears it, so this one came after the last good one
            return f"The last backup didn’t work: {failure['reason']}"
        since = _parse(success["at"] if success else config["enabled_at"])
        if self.clock() - since > WARN_AFTER:
            return (
                "No backup has worked for more than 3 days."
                if success
                else "No backup has been made since backups were turned on 3 days ago."
            )
        return None

    def status(self) -> dict:
        config = self.config()
        files = self.files()
        return {
            "enabled": config is not None,
            "folder": config["folder"] if config else None,
            "last_success": config.get("last_success") if config else None,
            "last_failure": config.get("last_failure") if config else None,
            "running": self.running,
            "warning": self.warning(config),
            "files": [
                {"name": p.name, "size": p.stat().st_size, "made_at": _iso(_made_at(p))}
                for p in reversed(files)
            ],
            "keep": KEEP,
            "left_out": LEFT_OUT,
        }

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # Making a backup ------------------------------------------------------------------

    def start(self, by: str) -> bool:
        """Back up now, in the background. False if one is already being made."""
        if self.config() is None:
            raise BackupError("Turn on backups first.")
        with self._config_lock:
            if self.running:
                return False
            self._thread = threading.Thread(
                target=self._make_logged, args=(by,), name="backup", daemon=True
            )
            self._thread.start()
        return True

    def _make_logged(self, by: str) -> None:
        with contextlib.suppress(BackupError):  # make() has recorded and logged it
            self.make(by)

    def make(self, by: str) -> Path:
        """Make one backup now (in this thread). Raises BackupError if it can't."""
        with self._lock:
            config = self.config()
            if config is None:
                raise BackupError("Turn on backups first.")
            try:
                path = self._write(config)
            except Exception as error:
                reason = str(error) if isinstance(error, BackupError) else _reason(error)
                if not isinstance(error, BackupError):
                    logger.exception("A backup failed")
                self._update(last_failure={"at": _iso(self.clock()), "reason": reason})
                self._log(by, "Backup failed", "—", reason)
                raise BackupError(reason) from error
            size = path.stat().st_size
            self._update(
                last_success={"at": _iso(self.clock()), "file": path.name, "size": size},
                last_failure=None,
            )
            removed = self._keep_newest(Path(config["folder"]))
            outcome = f"{path.name} · {size_words(size)}"
            if removed:
                outcome += f" · {removed} older {'backup' if removed == 1 else 'backups'} deleted"
            self._log(by, "Back up", "—", outcome)
            return path

    def _write(self, config: dict) -> Path:
        folder = Path(config["folder"])
        if not folder.is_dir():
            raise BackupError(f"The backup folder {folder} can’t be found. Is the drive connected?")
        self._remove_unfinished(folder)
        stamp = self.clock().strftime("%Y%m%d-%H%M%S")
        name, n = f"sighttrack-backup-{stamp}{SUFFIX}", 1
        while (folder / name).exists():
            n += 1
            name = f"sighttrack-backup-{stamp}-{n}{SUFFIX}"
        final = folder / name
        temp = folder / f".{final.name.removesuffix(SUFFIX)}.partial"
        about = {
            "app_version": __version__,
            "schema_version": self._schema_version,
            "made_at": _iso(self.clock()),
            "data_dir": str(self.data_dir.resolve()),
            "database": self._database_name(),
            "left_out": ["recordings", "cache"],
        }
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                writer = EncryptingWriter(out, config["keys"], about)
                with tarfile.open(fileobj=writer, mode="w|", format=tarfile.PAX_FORMAT) as tar:
                    self._add_contents(tar)
                writer.finish()
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, final)
            _sync_folder(folder)
        except BaseException:
            temp.unlink(missing_ok=True)  # never leave a part of a backup behind
            raise
        return final

    def _database_name(self) -> str:
        database = self.settings.paths.resolve(self.settings.paths.database).resolve()
        if not database.is_relative_to(self.data_dir.resolve()):
            raise BackupError(
                "The database is kept outside the data folder, which backups don’t support."
            )
        return database.relative_to(self.data_dir.resolve()).as_posix()

    def _add_contents(self, tar: tarfile.TarFile) -> None:
        _add_bytes(tar, f"data/{self._database_name()}", self._snapshot_database())
        for name in FOLDERS:
            root = self.data_dir / name
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames.sort()
                for filename in sorted(filenames):
                    path = Path(dirpath) / filename
                    if path.is_symlink() or not path.is_file():
                        continue
                    rel = path.relative_to(self.data_dir).as_posix()
                    _add_file(tar, f"data/{rel}", path)
        for name in FILES:
            path = self.data_dir / name
            if path.is_file() and not path.is_symlink():
                _add_file(tar, f"data/{name}", path)
        calibration = self.settings.paths.resolve(self.settings.paths.calibration_file)
        if calibration.is_file():
            _add_file(tar, "calibration.json", calibration)

    def _remove_unfinished(self, folder: Path) -> None:
        """Parts of backups left by a crash: encrypted, but of no use, so they go."""
        for path in folder.iterdir():
            if PARTIAL.match(path.name) and path.is_file() and not path.is_symlink():
                path.unlink(missing_ok=True)

    def _keep_newest(self, folder: Path) -> int:
        files = sorted((p for p in folder.iterdir() if made_by_us(p)), key=lambda p: p.name)
        old = files[:-KEEP]
        for path in old:
            path.unlink(missing_ok=True)
        return len(old)

    def delete_all(self, by: str) -> int:
        """Delete every backup file this app made in the backup folder."""
        config = self.config()
        if config is None:
            return 0
        with self._lock:
            folder = Path(config["folder"])
            files = [p for p in folder.iterdir() if made_by_us(p)] if folder.is_dir() else []
            for path in files:
                path.unlink(missing_ok=True)
            if folder.is_dir():
                self._remove_unfinished(folder)
            self._update(last_success=None, last_failure=None)
        self._log(by, "Delete backups", "—", f"{len(files)} deleted from {folder}")
        return len(files)

    # Once a day -------------------------------------------------------------------------

    def due(self) -> bool:
        config = self.config()
        if config is None or self.running:
            return False
        now = self.clock()
        success, failure = config.get("last_success"), config.get("last_failure")
        if failure and now - _parse(failure["at"]) < RETRY_AFTER:
            return False
        return success is None or now - _parse(success["at"]) >= EVERY

    def start_daily(self) -> None:
        def loop() -> None:
            while not self._stop.wait(CHECK_S):
                try:
                    if self.due():
                        self.start("system")
                except Exception:  # noqa: BLE001 - try again at the next check
                    logger.exception("Couldn’t start the daily backup")

        self._daily = threading.Thread(target=loop, name="daily-backup", daemon=True)
        self._daily.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(30)  # a backup in progress finishes or is cleaned up


def _made_at(path: Path) -> datetime:
    match = re.search(r"(\d{8}-\d{6})", path.name)
    try:
        return datetime.strptime(match.group(1), "%Y%m%d-%H%M%S").astimezone()
    except (AttributeError, ValueError):
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone()


def _reason(error: Exception) -> str:
    if isinstance(error, OSError) and error.strerror:
        if error.errno == 28:
            return "The backup drive is full."
        return f"{error.strerror}."
    return "Something went wrong while making it. The server log has the details."


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size, info.mtime, info.mode = len(data), int(time.time()), 0o600
    tar.addfile(info, io.BytesIO(data))


def _add_file(tar: tarfile.TarFile, name: str, path: Path) -> None:
    """Add a file as it is now; a file removed meanwhile (a person removed) is left out."""
    try:
        with open(path, "rb") as file:
            data = file.read()
            mtime = os.fstat(file.fileno()).st_mtime
    except FileNotFoundError:
        return
    info = tarfile.TarInfo(name)
    info.size, info.mtime, info.mode = len(data), int(mtime), 0o600
    tar.addfile(info, io.BytesIO(data))


def _sync_folder(folder: Path) -> None:
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)
