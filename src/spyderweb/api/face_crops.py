"""The saved photo of a person (or a quick look) cropped around its face, to compare with the
face a camera saw.

A photo is cropped only when exactly one face is found in it; otherwise there is no crop and
the page shows the whole photo. Crops are kept in memory only, never on disk, and forgotten
when the photos change, the person is removed or the quick look ends.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import numpy as np

from spyderweb.api.annotate import to_jpeg
from spyderweb.perception.engine import load_image
from spyderweb.watch.evidence import FACE_MARGIN

KEEP_BYTES = 16 * 1024 * 1024  # all the crops together; the least recently used go first
SMALLEST_ENTRY = 1024  # what remembering "no crop" counts as, so those are limited too
MAX_WIDTH = 800

Photo = tuple[object, Path]  # which photo it is (never given to another), and its file


class FaceCrops:
    def __init__(self, find_faces: Callable[[np.ndarray], list], keep_bytes: int = KEEP_BYTES):
        self._find_faces = find_faces
        self._keep_bytes = keep_bytes
        self._making = threading.Lock()  # one crop is made at a time
        self._lock = threading.Lock()  # guards everything below; held only for a moment
        self._crops: OrderedDict[tuple[str, object], bytes | None] = OrderedDict()
        self._bytes = 0
        self._changes = 0  # grows whenever something is forgotten

    def get(self, owner: str, current: Callable[[], Photo | None]) -> bytes | None:
        """The crop of the photo `owner` has now, or None if it hasn't exactly one face.

        `current` says which photo that is; KeyError if there is none any more. A crop whose
        photo changed while it was being made is thrown away and the new photo is used. An
        error is passed on and not remembered, so the next request tries again.
        """
        while True:
            with self._lock:
                changes = self._changes
            photo = self._still_there(current)
            key = (owner, photo[0])
            with self._lock:
                if key in self._crops:
                    self._crops.move_to_end(key)
                    return self._crops[key]
            with self._making:
                with self._lock:
                    if self._changes != changes:
                        continue  # it may be another photo now
                    if key in self._crops:  # made while this request waited
                        self._crops.move_to_end(key)
                        return self._crops[key]
                try:
                    crop = self._make(photo[1])
                except Exception:
                    if self._still_there(current) != photo:
                        continue
                    raise
                if self._still_there(current) != photo:
                    continue
                with self._lock:
                    if self._changes != changes:
                        continue
                    self._keep(key, crop)
                    return crop

    def forget(self, owner: str) -> None:
        """Drop the crops of a person or quick look, and any being made now."""
        with self._lock:
            self._changes += 1
            for key in [k for k in self._crops if k[0] == owner]:
                self._bytes -= _size(self._crops.pop(key))

    def _still_there(self, current: Callable[[], Photo | None]) -> Photo:
        photo = current()
        if photo is None or not photo[1].exists():
            raise KeyError("no photo")
        return photo

    def _keep(self, key: tuple[str, object], crop: bytes | None) -> None:
        self._crops[key] = crop
        self._bytes += _size(crop)
        while self._bytes > self._keep_bytes:
            self._bytes -= _size(self._crops.popitem(last=False)[1])

    def _make(self, path: Path) -> bytes | None:
        image = load_image(path)  # turned upright, as the browser shows it
        faces = self._find_faces(image)
        if len(faces) != 1:
            return None  # none, or it isn't clear which one: never guess
        h, w = image.shape[:2]
        x1, y1, x2, y2 = faces[0].bbox
        # The same margin as the camera's face pictures, so the two compare well.
        mx, my = int((x2 - x1) * FACE_MARGIN), int((y2 - y1) * FACE_MARGIN)
        crop = image[max(0, y1 - my) : min(h, y2 + my), max(0, x1 - mx) : min(w, x2 + mx)]
        return to_jpeg(crop, max_width=MAX_WIDTH) or None if crop.size else None


def _size(crop: bytes | None) -> int:
    return max(len(crop or b""), SMALLEST_ENTRY)
