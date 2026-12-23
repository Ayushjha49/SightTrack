"""Live frame sources: the Mac camera, a network stream, or a recording replayed in real time.

Every source yields `Frame`s at about `sample_fps`. Live captures always hand
out the newest frame and drop older ones, so processing never lags behind.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

import cv2

from spyderweb.sources.video import sample_frames
from spyderweb.types import Frame

STALL_TIMEOUT_S = 5.0  # a camera with no new picture for this long is treated as gone

_HOST = re.compile(r"^(?:[A-Za-z0-9.\-]+|\[[0-9A-Fa-f:.]+\])(?::\d+)?$")


def without_login(url: str) -> str:
    """The address with any login removed, safe to show and to log.

    Removes everything up to the last "@" before the host (a password may itself contain
    "@"), and the whole query string and fragment (some cameras take ?user=…&pwd=…). If
    what is left does not look like a host, the host is hidden rather than guessed.
    """
    scheme, sep, rest = url.partition("://")
    if not sep:
        scheme, rest = "", url
        if "@" not in rest and "?" not in rest and "#" not in rest:
            return url  # a camera number or a file path
    authority, slash, path = rest.partition("/")
    host = authority.rsplit("@", 1)[-1]
    host = re.split(r"[?#]", host, maxsplit=1)[0]
    path = re.split(r"[?#]", path, maxsplit=1)[0]
    if not _HOST.match(host):
        host = "(address hidden)"
        path = ""
        slash = ""
    prefix = f"{scheme}://" if sep else ""
    return f"{prefix}{host}{slash}{path}"


class LiveSource(Protocol):
    source_id: str

    def frames(self) -> Iterator[Frame]: ...

    def close(self) -> None: ...


class ReplaySource:
    """A recorded video played as if it were live (shown as REPLAY in the UI)."""

    def __init__(
        self, path: Path, sample_fps: float, realtime: bool = True, source_id: str | None = None
    ):
        self.path = path
        self.sample_fps = sample_fps
        self.realtime = realtime
        self.source_id = source_id or path.name
        self._stopped = False

    def frames(self) -> Iterator[Frame]:
        started = time.monotonic()
        for frame in sample_frames(self.path, self.sample_fps, self.source_id):
            if self._stopped:
                return
            if self.realtime:
                delay = frame.timestamp_s - (time.monotonic() - started)
                if delay > 0:
                    time.sleep(delay)
            yield frame

    def close(self) -> None:
        self._stopped = True


class CaptureSource:
    """A camera (device index, e.g. 0 for the Mac camera) or a stream URL (RTSP/HTTP).

    A background thread keeps only the latest frame; `frames()` samples it at
    `sample_fps`, so slow processing drops frames instead of building a backlog. Each
    captured picture is handed out at most once. When no new picture has arrived for
    `stall_timeout_s` (the camera died, or `read()` hangs), `frames()` ends, so the
    caller can show the camera offline and reconnect.

    The reader thread owns the capture: it releases it after its last `read()` returns,
    so `close()` never releases a capture that is still being read.
    """

    def __init__(
        self,
        target: int | str,
        sample_fps: float,
        source_id: str | None = None,
        stall_timeout_s: float = STALL_TIMEOUT_S,
    ):
        self.target = target
        self.sample_fps = sample_fps
        self.stall_timeout_s = stall_timeout_s
        self.source_id = source_id or (
            f"CAM-{target}" if isinstance(target, int) else without_login(target)
        )
        if isinstance(target, str) and target.startswith("rtsp://"):
            # RTSP over TCP: UDP drops packets on Wi-Fi and smears the picture.
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
            self._capture = cv2.VideoCapture(target, cv2.CAP_FFMPEG)
        else:
            self._capture = cv2.VideoCapture(target)
        if not self._capture.isOpened():
            self._capture.release()
            if isinstance(target, str):
                raise ValueError(
                    f"Could not open stream {without_login(target)!r}. Check the address, "
                    "the camera's username and password, and that it is on the same network."
                )
            raise ValueError(
                f"Could not open camera {target!r}. On macOS, allow camera access "
                "for your terminal in System Settings → Privacy & Security → Camera."
            )
        self._latest = None
        self._captured = 0  # pictures read so far; a picture is new when this has grown
        self._last_new = time.monotonic()  # when the newest picture arrived (or opening)
        self._lock = threading.Lock()
        self._running = True
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        try:
            while self._running:
                ok, image = self._capture.read()  # may block for a long time on a dead stream
                if not ok:
                    time.sleep(0.05)
                    continue
                with self._lock:
                    self._latest = image
                    self._captured += 1
                    self._last_new = time.monotonic()
        finally:
            self._capture.release()

    @property
    def stalled(self) -> bool:
        with self._lock:
            return time.monotonic() - self._last_new > self.stall_timeout_s

    def frames(self) -> Iterator[Frame]:
        interval = 1.0 / self.sample_fps
        started = time.monotonic()
        index = 0
        handed_out = 0  # `_captured` when the last picture was handed out
        while self._running and not self.stalled:
            tick = time.monotonic()
            with self._lock:
                image, captured = self._latest, self._captured
            if image is not None and captured != handed_out:
                handed_out = captured
                yield Frame(self.source_id, index, tick - started, image)
                index += 1
            time.sleep(max(0.0, interval - (time.monotonic() - tick)))

    def close(self) -> None:
        """Stop reading. The reader releases the capture once its current read returns."""
        self._running = False
        self._reader.join(timeout=1)


def open_source(
    spec: str,
    sample_fps: float,
    realtime: bool = True,
    source_id: str | None = None,
    stall_timeout_s: float = STALL_TIMEOUT_S,
) -> LiveSource:
    """'mac' → built-in camera; a digit → camera index; a URL → stream; else a video file.

    `source_id` names the camera in alerts (e.g. CAM-01); defaults depend on the source.
    """
    if spec == "mac":  # the laptop's own camera, even if a virtual camera (OBS) is index 0
        from spyderweb.sources.devices import built_in_camera_index

        return CaptureSource(
            built_in_camera_index(), sample_fps, source_id or "MAC-CAM", stall_timeout_s
        )
    if spec.isdigit():
        return CaptureSource(int(spec), sample_fps, source_id, stall_timeout_s)
    if "://" in spec:
        return CaptureSource(spec, sample_fps, source_id, stall_timeout_s)
    path = Path(spec)
    if not path.exists():
        raise ValueError(f"No such video file: {spec}")
    return ReplaySource(path, sample_fps, realtime, source_id)
