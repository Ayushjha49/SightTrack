"""Closing the app waits for its camera and warm-up threads, and for a database write.

A thread still inside the camera or model libraries when Python exits crashes it
("terminate called without an active exception"), so none may be left running.
"""

from __future__ import annotations

import threading
import time

import pytest

import spyderweb.api.runtime as runtime_module
from spyderweb.storage.db import Database
from test_camera_signal import FakeLive, wait_until
from test_saved_cameras import ADDRESS, World


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    yield w
    w.close()


def running(rt) -> list[threading.Thread]:
    return [thread for thread in rt._threads if thread.is_alive()]


class StuckLive(FakeLive):
    """A camera whose read never returns, until the test lets it go."""

    def __init__(self, release: threading.Event):
        super().__init__(0)
        self.release = release

    def frames(self):
        self.release.wait()
        yield from ()


def test_shutdown_leaves_no_camera_or_warm_up_thread_running(world: World):
    rt = world.runtime()
    rt.add_source("network", ADDRESS, "Back gate", "asha")
    rt.add_source("live", "0", "Desk", "asha", device_name="FaceTime HD Camera")
    rt = world.restart(rt)
    rt.warm_up()  # starts the restored network camera
    rt.reconnect_source("CAM-02")  # this computer's camera starts only when turned on
    wait_until(lambda: [s.status for s in rt.sources.values()] == ["online", "online"])
    reconnected = rt.sources["CAM-01"]
    rt.reconnect_source("CAM-01")  # the replaced thread is waited for too
    assert len(running(rt)) >= 2

    rt.shutdown()

    assert running(rt) == []
    assert reconnected.stop.is_set()
    assert rt.sources == {}


def test_shutdown_during_warm_up_starts_no_camera(world: World):
    rt = world.runtime()
    rt.add_source("network", ADDRESS, "Back gate", "asha")
    loading, loaded = threading.Event(), threading.Event()

    def slow_rearm():
        loading.set()
        loaded.wait(5)

    rt = world.restart(rt, rearm=slow_rearm)
    world.opened.clear()
    rt.warm_up()
    assert loading.wait(5)
    closer = threading.Thread(target=rt.shutdown)
    closer.start()
    wait_until(rt.closing.is_set)
    loaded.set()  # the models finish loading after shutdown has begun
    closer.join(5)

    assert not closer.is_alive()
    assert running(rt) == []
    assert world.opened == []  # no camera was opened


def test_a_camera_stuck_reading_does_not_hold_up_closing(world: World, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(runtime_module, "open_source", lambda *a, **k: StuckLive(release))
    monkeypatch.setattr(runtime_module, "SHUTDOWN_WAIT_S", 0.3)
    rt = world.runtime()
    rt.add_source("network", ADDRESS, "Back gate", "asha")
    wait_until(lambda: rt.sources["CAM-01"].status == "online")

    started = time.monotonic()
    rt.shutdown()

    assert time.monotonic() - started < 2
    release.set()  # let the stuck thread end, so it does not outlive the test


def test_no_camera_starts_after_shutdown(world: World):
    rt = world.runtime()
    rt.shutdown()
    rt.add_source("network", ADDRESS, "Back gate", "asha")
    assert running(rt) == []
    assert world.opened == []


def test_closing_the_database_waits_for_a_write_in_progress(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    writing = threading.Event()
    finished: list[str] = []

    def slow() -> int:
        writing.set()
        time.sleep(0.3)
        return 1

    db._conn.create_function("slow", 0, slow)

    def write() -> None:
        db._write("CREATE TABLE slow_write AS SELECT slow() AS x")
        finished.append("write")

    writer = threading.Thread(target=write)
    writer.start()
    assert writing.wait(5)
    db.close()
    finished.append("close")
    writer.join(5)

    assert finished == ["write", "close"]
