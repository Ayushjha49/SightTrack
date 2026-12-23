"""Network camera addresses, kept apart from everything else.

A camera's full address often holds its login, so it never goes into the database (or the
database's copies), the activity log, API answers or the page. Addresses live in one small
JSON file in the data folder that only this user can read (mode 0600 from the moment it is
created). Every change writes a new file next to it and swaps it in, so a crash never
leaves half a file.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from pathlib import Path

FILE_NAME = "camera-addresses.json"


class AddressBook:
    def __init__(self, data_dir: Path):
        self.path = data_dir / FILE_NAME
        self._lock = threading.Lock()

    def get(self, camera_id: str) -> str | None:
        with self._lock:
            return self._load().get(camera_id)

    def set(self, camera_id: str, address: str) -> None:
        with self._lock:
            addresses = self._load()
            addresses[camera_id] = address
            self._save(addresses)

    def forget(self, camera_id: str) -> None:
        with self._lock:
            addresses = self._load()
            if addresses.pop(camera_id, None) is not None:
                self._save(addresses)

    def _load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def _save(self, addresses: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(f".{FILE_NAME}.{os.getpid()}.tmp")
        temp.unlink(missing_ok=True)
        # Created with 0600, never wider even for a moment (the umask can only narrow it).
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(addresses, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                temp.unlink()
            raise
