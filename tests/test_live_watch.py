"""Live Watch with a fake engine and source: checks the M2 gate rules without models."""

import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from spyderweb.config import Settings
from spyderweb.perception.engine import DetectedFace
from spyderweb.storage.db import Database
from spyderweb.types import Frame, Template
from spyderweb.watch.alerts import AlertManager
from spyderweb.watch.runner import LiveWatch
from spyderweb.watch.watchlist import Watchlist

rng = np.random.default_rng(2)


def unit(v):
    return (v / np.linalg.norm(v)).astype(np.float32)


SUBJECT = unit(rng.normal(size=512))
STRANGER = unit(rng.normal(size=512))


def face(embedding, x: int, quality: float = 0.8) -> DetectedFace:
    return DetectedFace(
        bbox=(x, 40, x + 60, 120),
        landmarks=np.zeros((5, 2), dtype=np.float32),
        det_score=0.9,
        interocular_px=30,
        quality=quality,
        embedding=embedding,
    )


class FakeEngine:
    """Returns pre-scripted faces per frame index."""

    model_name = "arcface_r50"

    def __init__(self, script: dict[int, list[DetectedFace]]):
        self.script = script

    def analyze(self, image):
        return self.script.get(int(image[0, 0, 0]), [])


class FakeSource:
    source_id = "CAM-01"

    def __init__(self, n: int, fps: float = 5):
        self.n, self.fps = n, fps

    def frames(self) -> Iterator[Frame]:
        for i in range(self.n):
            image = np.full((200, 300, 3), i, dtype=np.uint8)  # pixel value = frame index
            yield Frame(self.source_id, i, i / self.fps, image)

    def close(self):
        pass


@pytest.fixture
def setup(tmp_path: Path):
    settings = Settings.model_validate(
        {"paths": {"data_dir": str(tmp_path), "database": str(tmp_path / "db.sqlite")}}
    )
    db = Database(settings.paths.database)
    watchlist = Watchlist([Template("SUB-0001", "arcface_r50", 1, 1, SUBJECT)])
    yield settings, db, watchlist
    db.close()


def test_one_alert_per_pass_and_nothing_stored_for_strangers(setup, tmp_path):
    settings, db, watchlist = setup
    # Subject walks left→right over 10 frames next to a stranger; quality improves mid-way.
    script = {
        i: [face(SUBJECT, 20 + i * 5, quality=0.5 + 0.04 * i), face(STRANGER, 220)]
        for i in range(10)
    }
    events = []
    watch = LiveWatch(
        FakeEngine(script), watchlist, db, settings, on_alert=lambda e, *_: events.append(e)
    )

    stats = watch.run(FakeSource(10))

    assert stats.alerts_raised == 1
    alerts = db.list_alerts()
    assert len(alerts) == 1 and alerts[0].subject_id == "SUB-0001"
    assert alerts[0].frames_seen == 10
    evidence = [p.name for p in (tmp_path / "evidence").iterdir()]
    assert evidence == [alerts[0].id]  # only the alert's folder exists
    assert {p.name for p in (tmp_path / "evidence" / alerts[0].id).iterdir()} == {
        "face.jpg",
        "frame.jpg",
    }
    assert [e.action for e in db.audit_log()] == ["Alert"]


def test_strangers_only_store_nothing(setup, tmp_path):
    settings, db, watchlist = setup
    script = {i: [face(STRANGER, 50)] for i in range(5)}
    watch = LiveWatch(FakeEngine(script), watchlist, db, settings)

    watch.run(FakeSource(5))

    assert db.list_alerts() == []
    assert not (tmp_path / "evidence").exists()


def test_faces_below_quality_gate_are_never_matched(setup):
    settings, db, watchlist = setup
    script = {0: [face(None, 50, quality=0.1)]}  # engine returns no embedding below the gate
    watch = LiveWatch(FakeEngine(script), watchlist, db, settings)

    stats = watch.run(FakeSource(1))

    assert stats.faces_rejected == 1 and db.list_alerts() == []


class RealtimeSource(FakeSource):
    """Delivers frames at their real rate, like a camera or a replay."""

    def frames(self) -> Iterator[Frame]:
        for frame in super().frames():
            time.sleep(1 / self.fps)
            yield frame


class SlowEngine(FakeEngine):
    def analyze(self, image):
        time.sleep(0.3)  # slower than one 5 fps interval
        return super().analyze(image)


def test_smooth_display_shows_every_frame_and_analyses_at_process_fps(setup):
    settings, db, watchlist = setup
    script = {i: [face(STRANGER, 20)] for i in range(25)}
    analysed: list[int] = []
    shown: list[tuple[int, int]] = []  # (frame index, boxes drawn)
    watch = LiveWatch(
        FakeEngine(script), watchlist, db, settings,
        on_frame=lambda f, d: analysed.append(f.index),
        on_display=lambda f, d: shown.append((f.index, len(d))),
        process_fps=5,
    )  # fmt: skip
    stats = watch.run(RealtimeSource(25, fps=25))

    assert [i for i, _ in shown] == list(range(25))  # nothing skipped on screen
    assert analysed == [0, 5, 10, 15, 20] and stats.frames == 5
    assert all(boxes == 1 for _, boxes in shown[2:])  # latest boxes reused between analyses


def test_slow_analysis_skips_frames_but_never_delays_display(setup):
    settings, db, watchlist = setup
    analysed: list[int] = []
    shown: list[int] = []
    watch = LiveWatch(
        SlowEngine({}), watchlist, db, settings,
        on_frame=lambda f, d: analysed.append(f.index),
        on_display=lambda f, d: shown.append(f.index),
        process_fps=5,
    )  # fmt: skip
    started = time.monotonic()
    watch.run(RealtimeSource(25, fps=25))

    assert shown == list(range(25)) and time.monotonic() - started < 2.0
    assert 1 <= len(analysed) <= 4 and analysed == sorted(analysed)  # skipped, newest first


# Restarts: a source that reconnects or plays again gets a new LiveWatch (and a new tracker
# whose track numbers start at 1 again) but keeps its AlertManager.


class Clock:
    """The wall clock used for cooldowns, moved by hand."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def frame(index: int) -> Frame:
    return Frame("CAM-01", index, index / 5, np.full((200, 300, 3), index, dtype=np.uint8))


def subject_watch(setup, alerts: AlertManager, clock: Clock) -> LiveWatch:
    settings, db, watchlist = setup
    script = {i: [face(SUBJECT, 50)] for i in range(10)}
    return LiveWatch(FakeEngine(script), watchlist, db, settings, alerts=alerts, clock=clock)


def seen_as_track(watch: LiveWatch, index: int) -> int:
    (decision,) = watch.process(frame(index))
    assert decision.candidate
    return decision.track_id


def test_restart_inside_cooldown_raises_no_new_alert(setup):
    _, db, _ = setup
    alerts, clock = AlertManager(cooldown_s=60), Clock()
    seen_as_track(subject_watch(setup, alerts, clock), 0)
    clock.now += 30
    after_restart = subject_watch(setup, alerts, clock)
    seen_as_track(after_restart, 0)

    assert after_restart.stats.alerts_raised == 0
    assert len(db.list_alerts()) == 1


def test_restart_after_cooldown_raises_a_new_alert_for_the_same_track_number(setup):
    _, db, _ = setup
    alerts, clock = AlertManager(cooldown_s=60), Clock()
    first_track = seen_as_track(subject_watch(setup, alerts, clock), 0)
    clock.now += 3600  # the person comes back an hour later
    after_restart = subject_watch(setup, alerts, clock)
    second_track = seen_as_track(after_restart, 0)

    assert first_track == second_track == 1  # the new tracker reuses the number
    assert after_restart.stats.alerts_raised == 1
    assert len(db.list_alerts()) == 2


def test_continuous_track_is_one_alert_even_past_the_cooldown(setup):
    _, db, _ = setup
    alerts, clock = AlertManager(cooldown_s=60), Clock()
    watch = subject_watch(setup, alerts, clock)
    first_track = seen_as_track(watch, 0)
    clock.now += 120  # e.g. analysis stalled; the track never broke
    assert seen_as_track(watch, 1) == first_track

    assert watch.stats.alerts_raised == 1
    (alert,) = db.list_alerts()
    assert alert.frames_seen == 2


def test_late_frame_from_the_old_run_is_not_a_track_of_the_new_run(setup):
    _, db, _ = setup
    alerts, clock = AlertManager(cooldown_s=60), Clock()
    old_run = subject_watch(setup, alerts, clock)
    new_run = subject_watch(setup, alerts, clock)  # reconnected while old_run was mid-frame
    seen_as_track(old_run, 0)  # the old worker finishes its frame: track 1 of the old run
    clock.now += 3600
    seen_as_track(new_run, 0)  # track 1 of the new run, after the cooldown

    assert new_run.stats.alerts_raised == 1
    assert len(db.list_alerts()) == 2
