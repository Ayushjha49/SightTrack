"""Searches with a photo: a face to look for in recorded videos only.

A search photo is not a person: nobody is added to People, and live cameras never look for
it (it is never put on the watchlist). Each search belongs to the session that started it:
nobody else can see its photo or results, or use it. The photo and its face data are kept
only for the search, and deleted when the person picks someone else, leaves the page, signs
out, after an hour, and when the server starts.

A page that is left (or a tab that is closed) while its photo is still uploading doesn't
know the search's id yet. So each upload carries a key the page made, and the page cancels
the key as it goes: a search whose key was cancelled is deleted, or never kept. A session
that has ended (signed out, or ended any other way) never keeps a search either.
"""

from __future__ import annotations

import contextlib
import logging
import secrets
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from spyderweb.types import Template

logger = logging.getLogger(__name__)

KEEP_S = 3600.0  # a search photo is deleted an hour after it was given
FOLDER = "searchphotos"
UPLOAD_KEY = r"^[A-Za-z0-9-]{8,64}$"  # made by the page for each upload


class SearchNotKeptError(Exception):
    """The search was not kept: its session has ended, or its page cancelled the upload."""

    def __init__(self, session_ended: bool):
        super().__init__("session ended" if session_ended else "upload cancelled")
        self.session_ended = session_ended


@dataclass
class SearchFace:
    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2 as fractions of the photo
    landmarks: list[list[float]]  # in pixels, to build the face data from


@dataclass
class PhotoSearch:
    id: str
    session: str
    photo: Path
    width: int
    height: int
    faces: list[SearchFace]
    created: float
    face: int | None = None  # the face chosen to look for
    template: Template | None = field(default=None, repr=False)
    upload_key: str | None = None

    def payload(self) -> dict:
        return {
            "id": self.id,
            "width": self.width,
            "height": self.height,
            "faces": [{"bbox": list(f.bbox)} for f in self.faces],
            "face": self.face,
        }


class PhotoSearches:
    """The search photos of every session, in memory, with their files in one folder."""

    def __init__(
        self,
        folder: Path,
        keep_s: float = KEEP_S,
        clock: Callable[[], float] = time.time,
        session_alive: Callable[[str], bool] = lambda session: True,
    ):
        self.folder = folder
        self.keep_s = keep_s
        self.clock = clock
        self.session_alive = session_alive
        self._lock = threading.Lock()
        self._searches: dict[str, PhotoSearch] = {}
        self._leftovers: set[Path] = set()  # files that couldn't be deleted yet: tried again
        self._cancelled: dict[tuple[str, str], float] = {}  # (session, upload key) -> when

    # Lifetime ------------------------------------------------------------------------

    def start_up(self) -> bool:
        """At server start no search is valid: delete every search photo left from before.
        Returns whether the folder is empty now."""
        if self.folder.exists():
            shutil.rmtree(self.folder, ignore_errors=True)
        if self.folder.exists() and any(self.folder.iterdir()):
            logger.warning("Couldn't delete the search photos in %s", self.folder)
            self._leftovers.update(p for p in self.folder.iterdir() if p.is_file())
            return False
        return True

    def add(
        self,
        session: str,
        photo: Path,
        width: int,
        height: int,
        faces: list[SearchFace],
        upload_key: str | None = None,
    ) -> PhotoSearch:
        """Keep a copy of `photo` for a new search of `session`. A session searches with one
        photo at a time: an earlier one is deleted first. Raises SearchNotKeptError (and keeps
        nothing) if the session has ended or the page cancelled this upload."""
        self.forget_session(session)
        search_id = f"PS-{secrets.token_hex(8).upper()}"
        self.folder.mkdir(parents=True, exist_ok=True)
        stored = self.folder / f"{search_id}{photo.suffix.lower() or '.jpg'}"
        shutil.copyfile(photo, stored)
        search = PhotoSearch(
            search_id, session, stored, width, height, faces, self.clock(), upload_key=upload_key
        )
        # Checked and kept in one step: signing out ends the session first and then deletes
        # its searches under this lock, so a search is either refused here or deleted there.
        with self._lock:
            ended = not self.session_alive(session)
            cancelled = upload_key is not None and (session, upload_key) in self._cancelled
            if not ended and not cancelled:
                self._searches[search_id] = search
        if ended or cancelled:
            self._delete(stored)
            raise SearchNotKeptError(session_ended=ended)
        return search

    def cancel_upload(self, session: str, upload_key: str) -> bool:
        """The page that sent this upload has gone. Delete its search if it is kept already,
        and otherwise never keep it. Returns whether the photo file is gone."""
        with self._lock:
            self._cancelled[(session, upload_key)] = self.clock()
            ids = [
                s.id
                for s in self._searches.values()
                if s.session == session and s.upload_key == upload_key
            ]
        return all([self.forget(search_id) for search_id in ids])

    def get(self, search_id: str, session: str | None) -> PhotoSearch | None:
        """The search, only for the session that started it, and only while it lasts."""
        with self._lock:
            search = self._searches.get(search_id)
        if search is None or session is None or search.session != session:
            return None
        if self.clock() - search.created >= self.keep_s:
            self.forget(search_id)
            return None
        return search

    def forget(self, search_id: str) -> bool:
        """Delete the photo and the face data. Returns whether the photo file is gone (if it
        isn't, it is tried again by `expire`; the face data is gone either way)."""
        with self._lock:
            search = self._searches.pop(search_id, None)
        if search is None:
            return True
        search.template = None
        return self._delete(search.photo)

    def forget_session(self, session: str) -> list[str]:
        """Every search of a session (it signed out, or started another). Returns their ids."""
        with self._lock:
            ids = [s.id for s in self._searches.values() if s.session == session]
        for search_id in ids:
            self.forget(search_id)
        return ids

    def expire(self) -> list[str]:
        """Delete searches older than an hour and those whose session has ended any other way
        (timed out, or the account was changed or removed), and retry files that couldn't be
        deleted."""
        now = self.clock()
        with self._lock:
            kept = list(self._searches.values())
            self._cancelled = {
                key: when for key, when in self._cancelled.items() if now - when < self.keep_s
            }
        old = [
            s.id
            for s in kept
            if now - s.created >= self.keep_s or not self.session_alive(s.session)
        ]
        for search_id in old:
            self.forget(search_id)
        for path in list(self._leftovers):
            self._delete(path)
        return old

    def ids(self) -> set[str]:
        with self._lock:
            return set(self._searches)

    def all_templates(self) -> list[Template]:
        """For tests and checks: every search face kept now."""
        with self._lock:
            return [s.template for s in self._searches.values() if s.template is not None]

    def _delete(self, path: Path) -> bool:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)
        if path.exists():
            logger.warning("Couldn't delete the search photo %s; trying again later", path.name)
            self._leftovers.add(path)
            return False
        self._leftovers.discard(path)
        return True
