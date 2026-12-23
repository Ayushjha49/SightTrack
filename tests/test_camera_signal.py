"""Cameras that lose signal: stalled captures end, offline time is kept, logins never shown.

Fake captures stand in for cv2.VideoCapture, and a fake watch for the face models, so
these tests need no camera and no models.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np
import pytest

import spyderweb.api.runtime as runtime_module
from spyderweb.api.runtime import Runtime
from spyderweb.config import Settings
from spyderweb.sources import live
from spyderweb.sources.live import CaptureSource, without_login
from spyderweb.types import Frame

SECRET = "Pa55@word-9"


# Addresses -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "shown"),
    [
        (
            "rtsp://admin:pass@10.0.0.5:554/Streaming/Channels/102",
            "rtsp://10.0.0.5:554/Streaming/Channels/102",
        ),
        (f"rtsp://admin:{SECRET}@10.0.0.5:554/live", "rtsp://10.0.0.5:554/live"),
        ("rtsp://admin:p@s@s@cam.local/live", "rtsp://cam.local/live"),
        ("rtsp://u:pa?ss@cam.local/x", "rtsp://cam.local/x"),
        ("http://10.0.0.5:8080/video?user=a&pwd=b", "http://10.0.0.5:8080/video"),
        ("http://10.0.0.5:8080/video#token=b", "http://10.0.0.5:8080/video"),
        ("http://10.0.0.5:8080?user=a&pwd=b", "http://10.0.0.5:8080"),
        ("rtsp://[fe80::1]:554/x", "rtsp://[fe80::1]:554/x"),
        ("http://192.168.1.12:8080/video", "http://192.168.1.12:8080/video"),
        ("0", "0"),
        ("/videos/corridor.mp4", "/videos/corridor.mp4"),
    ],
)
def test_without_login_keeps_only_host_and_path(address, shown):
    assert without_login(address) == shown


@pytest.mark.parametrize(
    "address",
    [
        "http://10.0.0.5?user=a@x.com&pwd=hunter2",  # "@" inside a query, no path
        "rtsp://admin:hunter2/@cam.local/x",  # "/" inside the password
        "user:hunter2@cam.local",  # no scheme
    ],
)
def test_without_login_never_leaks_a_password_even_from_odd_addresses(address):
    assert "hunter2" not in without_login(address)


class FakeCapture:
    """Stands in for cv2.VideoCapture. `script` is a list of "frame", "fail" or "block"."""

    def __init__(self, script: list[str], opened: bool = True):
        self.script = list(script)
        self.opened = opened
        self.released = threading.Event()
        self.reading = threading.Event()
        self.unblock = threading.Event()
        self.handed: list[np.ndarray] = []

    def isOpened(self) -> bool:  # noqa: N802 — the cv2 name
        return self.opened

    def read(self):
        step = self.script.pop(0) if self.script else "fail"
        if step == "frame":
            image = np.full((4, 4, 3), len(self.handed), dtype=np.uint8)
            self.handed.append(image)
            time.sleep(0.01)
            return True, image
        if step == "block":  # a dead stream: read() hangs
            self.reading.set()
            self.unblock.wait()
            self.reading.clear()
        time.sleep(0.01)
        return False, None

    def release(self) -> None:
        assert not self.reading.is_set(), "released while a read was still running"
        self.released.set()


def capture_with(monkeypatch, fake: FakeCapture) -> None:
    monkeypatch.setattr(live.cv2, "VideoCapture", lambda *args, **kwargs: fake)


def collect(source: CaptureSource, limit_s: float = 5.0) -> tuple[list[Frame], float]:
    started = time.monotonic()
    frames = []
    for frame in source.frames():
        frames.append(frame)
        assert time.monotonic() - started < limit_s, "frames() did not end"
    return frames, time.monotonic() - started


def test_frames_end_when_the_camera_stops_sending(monkeypatch):
    fake = FakeCapture(["frame", "frame", "frame"])  # then read() fails for ever
    capture_with(monkeypatch, fake)
    source = CaptureSource(0, sample_fps=100, stall_timeout_s=0.3)
    frames, took = collect(source)
    source.close()

    assert 1 <= len(frames) <= 3
    assert took < 2.0
    # The same captured picture is never handed out twice.
    assert len({id(f.image) for f in frames}) == len(frames)
    assert [f.index for f in frames] == list(range(len(frames)))
    assert fake.released.wait(2)


def test_a_single_picture_is_handed_out_once(monkeypatch):
    fake = FakeCapture(["frame"])
    capture_with(monkeypatch, fake)
    source = CaptureSource(0, sample_fps=200, stall_timeout_s=0.3)
    frames, _ = collect(source)
    source.close()
    assert len(frames) == 1


def test_a_blocked_read_ends_frames_and_is_not_released_mid_read(monkeypatch):
    fake = FakeCapture(["frame", "block"])
    capture_with(monkeypatch, fake)
    source = CaptureSource(0, sample_fps=100, stall_timeout_s=0.3)
    frames, took = collect(source)
    assert len(frames) == 1 and took < 2.0
    assert fake.reading.wait(1)

    source.close()  # returns although the reader is still stuck in read()
    assert not fake.released.is_set()

    fake.unblock.set()  # the stream finally gives up: now the reader releases it
    assert fake.released.wait(2)


def test_an_address_that_cannot_open_is_reported_without_its_password(monkeypatch):
    capture_with(monkeypatch, FakeCapture([], opened=False))
    with pytest.raises(ValueError) as error:
        CaptureSource(f"rtsp://admin:{SECRET}@10.0.0.9:554/live?pwd={SECRET}", 5)
    assert SECRET not in str(error.value) and "10.0.0.9:554/live" in str(error.value)


# Offline time in the runtime -----------------------------------------------------------


class FakeLive:
    """A live source that gives `count` pictures, then ends (the camera died)."""

    def __init__(self, count: int, gap_s: float = 0.02):
        self.count, self.gap_s = count, gap_s
        self.source_id = "fake"

    def frames(self):
        for i in range(self.count):
            time.sleep(self.gap_s)
            yield Frame("fake", i, i * self.gap_s, np.zeros((8, 8, 3), np.uint8))

    def close(self) -> None:
        pass


class FakeWatch:
    """Shows every frame, analyses nothing (no face models)."""

    def __init__(self, *args, on_display=None, **kwargs):
        self.on_display = on_display
        self._stop = threading.Event()

    def run(self, source):
        try:
            for frame in source.frames():
                if self._stop.is_set():
                    break
                self.on_display(frame, [])
        finally:
            source.close()

    def stop(self) -> None:
        self._stop.set()


@pytest.fixture
def rt(tmp_path: Path, monkeypatch):
    settings = Settings.model_validate(
        {"paths": {"data_dir": str(tmp_path), "database": str(tmp_path / "db.sqlite")}}
    )
    runtime = Runtime(settings)
    runtime._engine = object()  # never loaded: the fake watch does not use it
    monkeypatch.setattr(runtime_module, "LiveWatch", FakeWatch)
    monkeypatch.setattr(runtime_module, "RECONNECT_S", 0.05)
    events: list[dict] = []
    publish = runtime.bus.publish

    def record(event_type, /, **payload):
        if event_type == "source":
            events.append(payload)
        publish(event_type, **payload)

    monkeypatch.setattr(runtime.bus, "publish", record)
    runtime.events = events
    yield runtime
    runtime.shutdown()
    runtime.db.close()


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise TimeoutError


def test_a_camera_that_dies_and_comes_back(rt, monkeypatch):
    outcomes = [
        FakeLive(3),  # works, then dies
        ValueError("Could not open stream 'rtsp://10.0.0.5/x'."),  # retries fail
        ValueError("Could not open stream 'rtsp://10.0.0.5/x'."),
        FakeLive(10_000, gap_s=0.02),  # back, and stays up
    ]
    clock = iter(["2026-12-23T05:37:00", "2026-12-23T05:37:01", "2026-12-23T05:37:02"])
    monkeypatch.setattr(runtime_module, "now", lambda: next(clock, "2026-12-23T05:40:00"))

    def fake_open(*args, **kwargs):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(runtime_module, "open_source", fake_open)
    state = rt.add_source("network", "rtsp://10.0.0.5/x", "Back gate")

    # Waits for the event too: it is published just after `offline_since` is cleared.
    wait_until(
        lambda: (
            not outcomes and state.offline_since is None and rt.events[-1]["offline_since"] is None
        )
    )
    offline = [e for e in rt.events if e["status"] == "offline"]
    assert len(offline) == 3  # signal lost, then two failed retries
    since = {e["offline_since"] for e in offline}
    assert len(since) == 1 and None not in since  # set once, kept through the retries
    assert rt.events[-1]["status"] == "online" and rt.events[-1]["offline_since"] is None


def test_reconnecting_keeps_the_time_it_went_offline(rt, monkeypatch):
    monkeypatch.setattr(rt, "_run_source", lambda state: None)
    state = rt.add_source("network", "rtsp://10.0.0.5/x", "Back gate")
    rt._set_status(state, "offline", "signal lost")
    since = state.offline_since
    assert since is not None
    rt.reconnect_source(state.id)
    assert rt.sources[state.id].offline_since == since
    assert rt.source_payload(rt.sources[state.id])["offline_since"] == since
