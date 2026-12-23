"""Read frames from a recorded video file at a fixed sampling rate."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import cv2

from spyderweb.types import Frame

FALLBACK_FPS = 25.0


@dataclass(frozen=True)
class VideoInfo:
    fps: float
    frame_count: int
    width: int
    height: int

    @property
    def duration_s(self) -> float:
        return self.frame_count / self.fps if self.fps else 0.0


def _open(path: Path) -> cv2.VideoCapture:
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError(f"Could not open video: {path}")
    return capture


def video_info(path: Path) -> VideoInfo:
    capture = _open(path)
    try:
        return VideoInfo(
            fps=capture.get(cv2.CAP_PROP_FPS) or FALLBACK_FPS,
            frame_count=int(capture.get(cv2.CAP_PROP_FRAME_COUNT)),
            width=int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)),
            height=int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        )
    finally:
        capture.release()


def file_fingerprint(path: Path) -> str:
    """Fast content id: size plus the first and last MiB. Used as the index cache key."""
    size = path.stat().st_size
    digest = hashlib.sha256(str(size).encode())
    with path.open("rb") as f:
        digest.update(f.read(1 << 20))
        f.seek(max(0, size - (1 << 20)))
        digest.update(f.read(1 << 20))
    return digest.hexdigest()[:16]


def sample_frames(path: Path, sample_fps: float, source_id: str | None = None) -> Iterator[Frame]:
    """Yield roughly `sample_fps` frames per second of video, with their timestamps."""
    capture = _open(path)
    native_fps = capture.get(cv2.CAP_PROP_FPS) or FALLBACK_FPS
    step = max(1, round(native_fps / sample_fps))
    source_id = source_id or path.name
    index = 0
    try:
        while True:
            if index % step == 0:
                ok, image = capture.read()
                if not ok:
                    break
                yield Frame(
                    source_id=source_id, index=index, timestamp_s=index / native_fps, image=image
                )
            elif not capture.grab():  # skip without full decode
                break
            index += 1
    finally:
        capture.release()
