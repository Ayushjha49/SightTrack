"""Automatic clean-up: scheduling, races with live alerts and searches, and startup leftovers.

Everything runs in temporary folders with fake engines: no models, camera or data/.
"""

import logging
import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import yaml
from typer.testing import CliRunner

from spyderweb.api.app import create_app
from spyderweb.api.runtime import Runtime
from spyderweb.config import Settings, StorageConfig
from spyderweb.perception.engine import DetectedFace
from spyderweb.retrieval import index as index_module
from spyderweb.retrieval import indexing
from spyderweb.retrieval.index import FaceIndex
from spyderweb.retrieval.indexing import IndexStats, cache_key, load_or_index
from spyderweb.storage.db import Database
from spyderweb.storage.gc import run_gc
from spyderweb.types import Frame
from spyderweb.watch import runner as runner_module
from spyderweb.watch.alerts import AlertEvent, AlertManager, LiveAlert
from spyderweb.watch.runner import LiveWatch
from spyderweb.watch.watchlist import Watchlist
from test_api import LocalClient

DAY = 86400
LONG_AGO = "2020-01-01T00:00:00"


def settings_in(tmp_path: Path, **storage) -> Settings:
    return Settings.model_validate(
        {
            "paths": {
                "data_dir": str(tmp_path / "data"),
                "database": str(tmp_path / "data" / "spyder.db"),
                "index_cache_dir": str(tmp_path / "cache"),
                "calibration_file": str(tmp_path / "calibration.json"),
                "models_dir": str(tmp_path / "models"),
            },
            "storage": storage,
        }
    )


def alert(alert_id: str) -> LiveAlert:
    return LiveAlert(alert_id, "SUB-0001", "CAM-01", LONG_AGO, 0, 1, 0.5, 0.7, 0)


def make_dir(path: Path, age_s: float = 0) -> Path:
    path.mkdir(parents=True)
    (path / "face.jpg").write_bytes(b"x" * 1000)
    if age_s:
        stamp = time.time() - age_s
        os.utime(path / "face.jpg", (stamp, stamp))
        os.utime(path, (stamp, stamp))
    return path


def age(path: Path, seconds: float) -> None:
    stamp = time.time() - seconds
    os.utime(path, (stamp, stamp))


def resolve_long_ago(db: Database, alert_id: str, status: str) -> None:
    db.set_alert_status(alert_id, status)
    with db._conn:
        db._conn.execute("UPDATE alerts SET resolved_at = ? WHERE id = ?", (LONG_AGO, alert_id))


def wait_for(condition, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return condition()


# Scheduling -------------------------------------------------------------------------


def test_interval_is_configured_in_hours_and_defaults_to_one_day():
    from spyderweb.config import load_settings

    assert StorageConfig().cleanup_interval_hours == 24
    assert load_settings().storage.cleanup_interval_hours == 24  # set in configs/default.yaml
    with pytest.raises(ValueError):
        StorageConfig(cleanup_interval_hours=0)


def test_cleanup_runs_at_start_then_every_interval_without_real_waiting():
    from spyderweb.storage.gc import PeriodicCleanup

    runs, waits = [], []

    def fake_wait(timeout: float) -> bool:  # returns True when asked to stop
        waits.append(timeout)
        return len(waits) >= 3

    job = PeriodicCleanup(runs.append, interval_s=DAY, wait=fake_wait)
    job.start()
    job.thread.join(timeout=2)

    assert not job.thread.is_alive()
    assert runs == [True, False, False]  # startup run, then two scheduled runs
    assert waits == [DAY, DAY, DAY]


def test_runtime_schedules_cleanup_with_the_configured_interval(tmp_path):
    runtime = Runtime(settings_in(tmp_path, cleanup_interval_hours=0.5))
    waits = []

    def fake_wait(timeout: float) -> bool:
        waits.append(timeout)
        return True

    runtime.start_cleanup(wait=fake_wait)
    runtime.cleanup.thread.join(timeout=2)
    assert waits == [1800]


def test_a_failing_cleanup_is_logged_and_the_schedule_continues(caplog):
    from spyderweb.storage.gc import PeriodicCleanup

    runs = []

    def job(startup: bool) -> None:
        runs.append(startup)
        if startup:
            raise OSError("disk unplugged")

    waits = iter([False, True])
    cleanup = PeriodicCleanup(job, interval_s=DAY, wait=lambda _: next(waits))
    with caplog.at_level(logging.ERROR):
        cleanup.start()
        cleanup.thread.join(timeout=2)

    assert runs == [True, False]  # the failure did not end the schedule
    assert "disk unplugged" in caplog.text


def test_shutdown_stops_the_schedule_promptly():
    from spyderweb.storage.gc import PeriodicCleanup

    ran = threading.Event()
    cleanup = PeriodicCleanup(lambda startup: ran.set(), interval_s=DAY)
    cleanup.start()
    assert ran.wait(2)

    started = time.monotonic()
    cleanup.stop()
    assert time.monotonic() - started < 1
    assert not cleanup.thread.is_alive()


# Server lifecycle -------------------------------------------------------------------


def test_server_cleans_up_at_startup(tmp_path):
    settings = settings_in(tmp_path)
    data = tmp_path / "data"
    db = Database(data / "spyder.db")
    db.upsert_alert(alert("ALT-0001"), make_dir(data / "evidence" / "ALT-0001"))
    resolve_long_ago(db, "ALT-0001", "confirmed")
    make_dir(data / "evidence" / "ALT-0099", age_s=2 * DAY)  # orphan
    leftover = data / "quickscans" / "QS-ABC123.jpg"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(b"photo")
    age(leftover, 60)

    app = create_app(settings, warm_up=False)
    with LocalClient(app):
        assert wait_for(lambda: not leftover.exists())
        evidence = data / "evidence"
        assert wait_for(lambda: not (evidence / "ALT-0001").exists())
        assert (evidence / "ALT-0099").exists()  # orphans are never deleted automatically


def test_a_slow_cleanup_does_not_delay_startup(tmp_path, monkeypatch):
    release = threading.Event()
    started = threading.Event()

    def slow(self, startup: bool = False):
        started.set()
        release.wait(5)

    monkeypatch.setattr(Runtime, "run_cleanup", slow)
    app = create_app(settings_in(tmp_path), warm_up=False)
    try:
        with LocalClient(app) as client:
            assert started.wait(2)
            assert client.get("/api/health").status_code == 200  # served while cleanup runs
            release.set()
    finally:
        release.set()


def test_a_failing_cleanup_does_not_stop_the_server(tmp_path, monkeypatch, caplog):
    def broken(self, startup: bool = False):
        raise RuntimeError("cleanup exploded")

    monkeypatch.setattr(Runtime, "run_cleanup", broken)
    app = create_app(settings_in(tmp_path), warm_up=False)
    with caplog.at_level(logging.ERROR), LocalClient(app) as client:
        assert wait_for(lambda: "cleanup exploded" in caplog.text)
        assert client.get("/api/health").status_code == 200


def test_server_shutdown_stops_the_cleanup_thread(tmp_path):
    app = create_app(settings_in(tmp_path), warm_up=False)
    with LocalClient(app):
        thread = app.state.runtime.cleanup.thread
        assert thread.is_alive()  # waiting for the next run
    assert not thread.is_alive()


# Rules ------------------------------------------------------------------------------


def test_unreviewed_evidence_is_never_cleaned_up(tmp_path):
    runtime = Runtime(settings_in(tmp_path, evidence_retention_days=7))
    evidence = runtime.evidence_root
    for alert_id in ("ALT-0001", "ALT-0002", "ALT-0003", "ALT-0004"):
        runtime.db.upsert_alert(alert(alert_id), make_dir(evidence / alert_id, age_s=30 * DAY))
    runtime.db.set_alert_status("ALT-0002", "escalated")
    runtime.db.set_alert_status("ALT-0003", "rejected")  # resolved just now: within retention
    resolve_long_ago(runtime.db, "ALT-0004", "confirmed")

    runtime.run_cleanup(startup=True)

    kept = sorted(p.name for p in evidence.iterdir())
    assert kept == ["ALT-0001", "ALT-0002", "ALT-0003"]  # unverified, escalated, recent


def test_cleanup_logs_one_line_with_counts_only(tmp_path):
    runtime = Runtime(settings_in(tmp_path))
    evidence = runtime.evidence_root
    runtime.db.upsert_alert(alert("ALT-0007"), make_dir(evidence / "ALT-0007"))
    resolve_long_ago(runtime.db, "ALT-0007", "rejected")
    make_dir(evidence / "ALT-0042", age_s=2 * DAY)  # orphan
    make_dir(tmp_path / "cache" / "abc123_arcface_r50", age_s=30 * DAY)
    quick = runtime.data_dir / "quickscans" / "QS-77AA11.jpg"
    quick.parent.mkdir(parents=True)
    quick.write_bytes(b"photo")
    age(quick, 60)

    runtime.run_cleanup(startup=True)

    lines = [e for e in runtime.db.audit_log() if e.action == "Clean-up"]
    assert len(lines) == 1
    line = lines[0]
    assert line.operator == "system"
    assert "1 evidence" in line.outcome  # the resolved alert; the orphan is kept
    assert "1 index" in line.outcome and "1 quick" in line.outcome
    text = f"{line.subject} {line.outcome}"
    for secret in ("ALT-", "QS-", "abc123", str(tmp_path), "SUB-"):
        assert secret not in text


def test_cleanup_writes_nothing_to_the_log_when_nothing_was_removed(tmp_path):
    runtime = Runtime(settings_in(tmp_path))
    runtime.db.upsert_alert(alert("ALT-0001"), make_dir(runtime.evidence_root / "ALT-0001"))

    runtime.run_cleanup(startup=True)
    runtime.run_cleanup()

    assert runtime.db.audit_log() == []


# Quick-scan leftovers ---------------------------------------------------------------


def test_quick_scan_files_are_removed_only_at_server_startup(tmp_path):
    runtime = Runtime(settings_in(tmp_path))
    folder = runtime.data_dir / "quickscans"
    folder.mkdir(parents=True)
    leftover = folder / "QS-OLD001.jpg"
    leftover.write_bytes(b"photo")
    age(leftover, 60)

    runtime.run_cleanup()  # a scheduled run: quick scans may be in use
    assert leftover.exists()

    current = folder / "QS-NEW001.jpg"  # made by this server after it started
    current.write_bytes(b"photo")
    # On Linux a file's time can be about 1 ms behind time.time(), so set it clearly later.
    os.utime(current, (runtime.started_at + 60, runtime.started_at + 60))
    runtime.run_cleanup(startup=True)
    assert not leftover.exists()
    assert current.exists()


def test_spyderweb_gc_command_keeps_quick_scan_files(tmp_path):
    from spyderweb.cli import app as cli

    settings = settings_in(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump({"paths": settings.paths.model_dump(mode="json")}))
    db = Database(tmp_path / "data" / "spyder.db")
    db.upsert_alert(alert("ALT-0001"), make_dir(tmp_path / "data" / "evidence" / "ALT-0001"))
    resolve_long_ago(db, "ALT-0001", "confirmed")
    quick = tmp_path / "data" / "quickscans" / "QS-INUSE1.jpg"
    quick.parent.mkdir(parents=True)
    quick.write_bytes(b"photo")
    age(quick, DAY)

    result = CliRunner().invoke(cli, ["gc", "--config", str(config)])

    assert result.exit_code == 0, result.output
    assert "Removed 1 item" in result.output
    assert quick.exists()


# Race 1: new live alert evidence vs the orphan rule ---------------------------------


class StubEngine:
    model_name = "arcface_r50"


def test_new_alert_evidence_survives_a_cleanup_before_its_row_is_saved(tmp_path, monkeypatch):
    settings = settings_in(tmp_path)
    db = Database(tmp_path / "data" / "spyder.db")
    watch = LiveWatch(StubEngine(), Watchlist(), db, settings, alerts=AlertManager(60))
    real_save = runner_module.save_evidence

    def save_then_cleanup(root, alert_id, image, bbox):
        folder = real_save(root, alert_id, image, bbox)
        # Clean-up (even `gc --orphans`) runs in the gap between the images and the alert row.
        run_gc(db, tmp_path / "data", tmp_path / "cache", settings.storage, delete_orphans=True)
        return folder

    monkeypatch.setattr(runner_module, "save_evidence", save_then_cleanup)
    frame = Frame("CAM-01", 0, 0.0, np.zeros((120, 160, 3), dtype=np.uint8))
    face = DetectedFace((40, 30, 80, 90), np.zeros((5, 2), np.float32), 0.9, 30, 0.8, None)

    watch._record(AlertEvent.RAISED, alert("ALT-0001"), frame, face)

    folder = tmp_path / "data" / "evidence" / "ALT-0001"
    assert (folder / "face.jpg").exists() and (folder / "frame.jpg").exists()
    assert db.get_alert("ALT-0001") is not None


def test_orphans_option_removes_old_orphans_but_not_ones_being_written(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    evidence = tmp_path / "evidence"
    make_dir(evidence / "ALT-0001", age_s=2 * 3600)
    make_dir(evidence / "ALT-0002")  # being written right now

    report = run_gc(db, tmp_path, tmp_path / "cache", StorageConfig(), delete_orphans=True)

    assert [p.name for p in report.removed] == ["ALT-0001"]
    assert (evidence / "ALT-0002").exists()


# Race 2: index cache vs a search loading or saving it -------------------------------


def one_face_index() -> FaceIndex:
    index = FaceIndex()
    index.add(
        np.ones(8, dtype=np.float32) / np.sqrt(8), source_id="clip.mp4", frame_index=0,
        timestamp_s=0.0, track_id=1, bbox=(0, 0, 10, 10), quality=0.9,
    )  # fmt: skip
    return index


def run_in_thread(fn) -> tuple[threading.Thread, dict]:
    outcome: dict = {}

    def target():
        try:
            outcome["value"] = fn()
        except Exception as error:  # noqa: BLE001
            outcome["error"] = error

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, outcome


def test_cleanup_does_not_remove_an_index_while_a_search_loads_it(tmp_path, monkeypatch):
    settings = settings_in(tmp_path)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    folder = tmp_path / "cache" / cache_key(video, settings, "arcface_r50")
    one_face_index().save(folder)
    age(folder, 30 * DAY)  # past the maximum age: clean-up wants it gone

    loading, release = threading.Event(), threading.Event()
    real_read = index_module.faiss.read_index

    def slow_read(path):
        loading.set()
        release.wait(5)
        return real_read(path)

    monkeypatch.setattr(index_module.faiss, "read_index", slow_read)
    db = Database(tmp_path / "db.sqlite")

    search, searched = run_in_thread(lambda: load_or_index(StubEngine(), video, settings))
    assert loading.wait(2)
    gc, _ = run_in_thread(lambda: run_gc(db, tmp_path, tmp_path / "cache", settings.storage))
    gc.join(timeout=0.5)
    still_there = (folder / "records.json").exists()
    release.set()
    search.join(timeout=5)
    gc.join(timeout=5)

    assert still_there, "clean-up removed the index while it was being loaded"
    assert "error" not in searched, searched.get("error")
    assert len(searched["value"][0]) == 1


def test_cleanup_does_not_remove_an_index_while_a_search_saves_it(tmp_path, monkeypatch):
    settings = settings_in(tmp_path, index_cache_max_age_days=0)  # every cache is "old"
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    stats = IndexStats(1, 1, 0, 1, 0.1)
    monkeypatch.setattr(indexing, "index_video", lambda *a, **k: (one_face_index(), stats))

    saving, release = threading.Event(), threading.Event()
    real_write = index_module.faiss.write_index

    def slow_write(index, path):
        real_write(index, path)
        saving.set()  # faces written, records not yet
        release.wait(5)

    monkeypatch.setattr(index_module.faiss, "write_index", slow_write)
    db = Database(tmp_path / "db.sqlite")
    (tmp_path / "cache").mkdir()

    search, searched = run_in_thread(lambda: load_or_index(StubEngine(), video, settings))
    assert saving.wait(2)
    time.sleep(0.05)  # the half-written folder is now older than "now"
    gc, _ = run_in_thread(lambda: run_gc(db, tmp_path, tmp_path / "cache", settings.storage))
    gc.join(timeout=0.5)
    folder = tmp_path / "cache" / cache_key(video, settings, "arcface_r50")
    still_there = (folder / "faces.faiss").exists()
    release.set()
    search.join(timeout=5)
    gc.join(timeout=5)

    assert still_there, "clean-up removed the index while it was being saved"
    assert "error" not in searched, searched.get("error")
