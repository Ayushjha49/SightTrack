"""Clean-up safety: a lost or replaced database, deletions that fail, and recording deletion.

Temporary folders only; no models, camera or data/.
"""

import logging
import os
import shutil
import threading
import time
from pathlib import Path

import yaml
from typer.testing import CliRunner

from spyderweb.api.runtime import Runtime
from spyderweb.config import Settings
from spyderweb.sources.video import file_fingerprint
from spyderweb.storage import gc as gc_module
from spyderweb.storage.db import Database
from spyderweb.storage.locks import index_cache_lock
from spyderweb.watch.alerts import LiveAlert
from spyderweb.watch.runner import LiveWatch
from spyderweb.watch.watchlist import Watchlist

DAY = 86400
LONG_AGO = "2020-01-01T00:00:00"


def settings_in(tmp_path: Path) -> Settings:
    return Settings.model_validate(
        {
            "paths": {
                "data_dir": str(tmp_path / "data"),
                "database": str(tmp_path / "data" / "spyder.db"),
                "index_cache_dir": str(tmp_path / "cache"),
                "calibration_file": str(tmp_path / "calibration.json"),
                "models_dir": str(tmp_path / "models"),
            }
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


def resolve_long_ago(db: Database, alert_id: str, status: str = "confirmed") -> None:
    db.set_alert_status(alert_id, status)
    with db._conn:
        db._conn.execute("UPDATE alerts SET resolved_at = ? WHERE id = ?", (LONG_AGO, alert_id))


def move_database_aside(tmp_path: Path) -> None:
    """The database file is replaced: the old file goes, a new empty one is made."""
    db_file = tmp_path / "data" / "spyder.db"
    db_file.rename(db_file.with_name("spyder.db.old"))


def cli_config(tmp_path: Path) -> Path:
    config = tmp_path / "config.yaml"
    paths = settings_in(tmp_path).paths.model_dump(mode="json")
    config.write_text(yaml.safe_dump({"paths": paths}))
    return config


# 1. Lost or replaced database -------------------------------------------------------


def test_startup_cleanup_keeps_evidence_when_the_database_was_replaced(tmp_path, caplog):
    settings = settings_in(tmp_path)
    evidence = tmp_path / "data" / "evidence"
    old = Runtime(settings)
    for alert_id in ("ALT-0001", "ALT-0002", "ALT-0003"):
        old.db.upsert_alert(alert(alert_id), make_dir(evidence / alert_id, age_s=2 * DAY))
    old.db.set_alert_status("ALT-0002", "escalated")
    old.db._conn.close()
    move_database_aside(tmp_path)

    runtime = Runtime(settings)  # new, empty database
    runtime.db.upsert_alert(alert("ALT-0004"), make_dir(evidence / "ALT-0004"))
    resolve_long_ago(runtime.db, "ALT-0004")  # resolved past retention: still cleaned up
    with caplog.at_level(logging.WARNING):
        report = runtime.run_cleanup(startup=True)

    assert sorted(p.name for p in evidence.iterdir()) == ["ALT-0001", "ALT-0002", "ALT-0003"]
    assert [p.name for p in report.removed] == ["ALT-0004"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "3" in warnings[0]
    assert "ALT-" not in warnings[0] and str(tmp_path) not in warnings[0]


def test_scheduled_cleanup_never_deletes_orphans_however_old(tmp_path):
    runtime = Runtime(settings_in(tmp_path))
    make_dir(runtime.evidence_root / "ALT-0042", age_s=365 * DAY)

    runtime.run_cleanup()

    assert (runtime.evidence_root / "ALT-0042").exists()


def test_gc_command_keeps_orphans_by_default_and_reports_them(tmp_path):
    from spyderweb.cli import app as cli

    Database(tmp_path / "data" / "spyder.db")
    evidence = tmp_path / "data" / "evidence"
    make_dir(evidence / "ALT-0001", age_s=2 * DAY)
    make_dir(evidence / "ALT-0002", age_s=2 * DAY)

    result = CliRunner().invoke(cli, ["gc", "--config", str(cli_config(tmp_path))])

    assert result.exit_code == 0, result.output
    assert sorted(p.name for p in evidence.iterdir()) == ["ALT-0001", "ALT-0002"]
    assert "2 evidence folder" in result.output and "--orphans" in result.output


def test_gc_command_orphans_option_deletes_them_but_keeps_recent_ones(tmp_path):
    from spyderweb.cli import app as cli

    Database(tmp_path / "data" / "spyder.db")
    evidence = tmp_path / "data" / "evidence"
    make_dir(evidence / "ALT-0001", age_s=2 * 3600)
    make_dir(evidence / "ALT-0002")  # changed in the last hour: may be a new alert

    result = CliRunner().invoke(cli, ["gc", "--orphans", "--config", str(cli_config(tmp_path))])

    assert result.exit_code == 0, result.output
    assert [p.name for p in evidence.iterdir()] == ["ALT-0002"]


def test_new_alert_numbers_skip_existing_evidence_folders(tmp_path):
    settings = settings_in(tmp_path)
    evidence = tmp_path / "data" / "evidence"
    for alert_id in ("ALT-0001", "ALT-0002", "ALT-0007"):
        make_dir(evidence / alert_id)
    (evidence / "notes").mkdir()  # not an alert folder: ignored

    runtime = Runtime(settings)  # empty database: it alone would start at ALT-0001
    assert runtime._take_alert_number() == 8

    class StubEngine:
        model_name = "arcface_r50"

    watch = LiveWatch(StubEngine(), Watchlist(), runtime.db, settings)  # spydercam path
    _, raised = watch.alerts.observe(
        "SUB-0001", "CAM-01", 1, 0.0, 0.9, 0.8, 0, run=watch._alert_run
    )
    # 8 was given out above and is saved, so the command-line path never uses it again.
    assert raised.alert_id == "ALT-0009"


# 2. Deletions that fail ---------------------------------------------------------------


def test_a_folder_that_cannot_be_deleted_is_not_counted(tmp_path, monkeypatch, caplog):
    runtime = Runtime(settings_in(tmp_path))
    evidence = runtime.evidence_root
    for alert_id in ("ALT-0001", "ALT-0002"):
        runtime.db.upsert_alert(alert(alert_id), make_dir(evidence / alert_id))
        resolve_long_ago(runtime.db, alert_id)
    real_rmtree = shutil.rmtree

    def stuck_rmtree(path, ignore_errors=False, **kwargs):
        if Path(path).name == "ALT-0001":  # e.g. a permission error
            if not ignore_errors:
                raise PermissionError(path)
            return
        real_rmtree(path, ignore_errors=ignore_errors, **kwargs)

    monkeypatch.setattr(gc_module.shutil, "rmtree", stuck_rmtree)
    with caplog.at_level(logging.WARNING):
        report = runtime.run_cleanup()

    assert (evidence / "ALT-0001").exists() and not (evidence / "ALT-0002").exists()
    assert [p.name for p in report.removed] == ["ALT-0002"]
    assert report.failed == 1
    lines = [e.outcome for e in runtime.db.audit_log() if e.action == "Clean-up"]
    assert lines == ["Removed 1 evidence folder"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("1" in w and "could not" in w.lower() for w in warnings)


def test_one_failed_deletion_does_not_stop_the_rest(tmp_path, monkeypatch):
    runtime = Runtime(settings_in(tmp_path))
    folder = runtime.data_dir / "quickscans"
    folder.mkdir(parents=True)
    for name in ("QS-AAAAAA.jpg", "QS-BBBBBB.jpg", "QS-CCCCCC.jpg"):
        (folder / name).write_bytes(b"photo")
        os.utime(folder / name, (time.time() - 60,) * 2)
    runtime.db.upsert_alert(alert("ALT-0001"), make_dir(runtime.evidence_root / "ALT-0001"))
    resolve_long_ago(runtime.db, "ALT-0001")
    real_unlink = Path.unlink

    def stuck_unlink(self, missing_ok=False):
        if self.name == "QS-AAAAAA.jpg":
            raise PermissionError(self)
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", stuck_unlink)
    report = runtime.run_cleanup(startup=True)

    assert sorted(p.name for p in folder.iterdir()) == ["QS-AAAAAA.jpg"]
    assert not (runtime.evidence_root / "ALT-0001").exists()
    assert report.quick_scans == 2 and report.failed == 1


# 3. Deleting a recording ----------------------------------------------------------------


def test_deleting_a_recording_waits_for_a_search_loading_its_index(tmp_path):
    runtime = Runtime(settings_in(tmp_path))
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    recording = runtime.db.add_recording(video, "clip", "CAM-01", 1.0)
    cache = tmp_path / "cache"
    index = make_dir(cache / f"{file_fingerprint(video)}_arcface_r50")

    loading, release = threading.Event(), threading.Event()

    def search_loading():
        with index_cache_lock(cache):  # what load_or_index holds while it reads
            loading.set()
            release.wait(5)

    search = threading.Thread(target=search_loading, daemon=True)
    search.start()
    assert loading.wait(2)
    delete = threading.Thread(
        target=runtime.delete_recording, args=(recording.id, "op.test"), daemon=True
    )
    delete.start()
    delete.join(timeout=0.5)
    still_there = index.exists()
    release.set()
    search.join(timeout=5)
    delete.join(timeout=5)

    assert still_there, "the index was deleted while a search was loading it"
    assert not index.exists() and not delete.is_alive()
