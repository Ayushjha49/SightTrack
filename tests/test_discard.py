"""Discarding sightings, and how long their pictures are kept.

Discarding deletes the pictures first and checks they are gone; only then the sighting. A
camera still updating a discarded sighting writes nothing for it again, and a sighting number
is never given out twice. Pictures go 1 day after "Someone else", 1, 7 or 30 days after
"It's them", and 30 days after a sighting nobody answered, which first says so for 3 days."""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from spyderweb.api.app import create_app
from spyderweb.api.runtime import Runtime
from spyderweb.backup.backups import FILES
from spyderweb.config import StorageConfig
from spyderweb.perception.engine import DetectedFace
from spyderweb.storage.db import UPGRADES, Database
from spyderweb.storage.gc import GcReport, deletion_day, purge_evidence
from spyderweb.storage.saved_settings import saved_settings_path
from spyderweb.types import Frame
from spyderweb.watch.alerts import AlertEvent, AlertManager, LiveAlert
from spyderweb.watch.runner import LiveWatch
from spyderweb.watch.watchlist import Watchlist
from test_accounts import all_rows
from test_alert_hours import make_current_release_database
from test_answers import add_sighting
from test_api import LocalClient, another, settings_in, signed_in
from test_db_upgrades import version_of
from test_honest_removal import locked

CAN_LOCK = not (hasattr(os, "geteuid") and os.geteuid() == 0)  # root can delete anything
needs_lock = pytest.mark.skipif(not CAN_LOCK, reason="root can delete anything")


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        c.rt = c.app.state.runtime
        c.events = []
        publish = c.rt.bus.publish

        def record(event_type, /, **payload):
            c.events.append((event_type, payload))
            publish(event_type, **payload)

        c.rt.bus.publish = record
        yield signed_in(c, "asha")


def discard(client, *ids, who=None):
    return (who or client).post("/api/alerts/discard", json={"ids": list(ids)})


def last_log(rt: Runtime):
    return rt.db.audit_log()[0]


# Discarding ----------------------------------------------------------------------------


def test_a_discard_deletes_the_pictures_then_the_sighting(client):
    rt = client.rt
    folder = add_sighting(rt.db, rt.evidence_root)
    reply = discard(client, "ALT-0001")
    assert reply.status_code == 200
    assert reply.json() == {"discarded": ["ALT-0001"], "kept": [], "missing": []}
    assert not folder.exists()
    assert rt.db.get_alert("ALT-0001") is None
    assert client.get("/api/alerts/ALT-0001").status_code == 404
    assert ("alerts_discarded", {"ids": ["ALT-0001"]}) in client.events


def test_the_log_says_who_and_the_number_and_nothing_more(client):
    rt = client.rt
    add_sighting(rt.db, rt.evidence_root)
    discard(client, "ALT-0001")
    entry = last_log(rt)
    assert (entry.operator, entry.action, entry.subject, entry.outcome) == (
        "asha", "Discard sighting", "—", "ALT-0001",
    )  # fmt: skip


def test_staff_cannot_discard(client):
    rt = client.rt
    folder = add_sighting(rt.db, rt.evidence_root)
    sam = another(client, "sam", "staff")
    assert discard(client, "ALT-0001", who=sam).status_code == 403
    assert folder.exists() and rt.db.get_alert("ALT-0001") is not None


@needs_lock
def test_a_sighting_whose_pictures_cant_be_deleted_is_kept(client):
    rt = client.rt
    folder = add_sighting(rt.db, rt.evidence_root)
    with locked(folder):
        reply = discard(client, "ALT-0001").json()
    assert reply == {"discarded": [], "kept": ["ALT-0001"], "missing": []}
    assert rt.db.get_alert("ALT-0001") is not None and (folder / "face.jpg").exists()
    assert "ALT-0001" not in rt._discarded  # the camera may keep updating it
    entry = last_log(rt)
    assert (entry.action, entry.outcome) == ("Discard sighting failed", "ALT-0001")
    assert not any(kind == "alerts_discarded" for kind, _ in client.events)


@needs_lock
def test_several_at_once_with_one_failing(client):
    rt = client.rt
    folders = {i: add_sighting(rt.db, rt.evidence_root, f"ALT-000{i}") for i in (1, 2, 3)}
    with locked(folders[2]):
        reply = discard(client, "ALT-0001", "ALT-0002", "ALT-0003", "ALT-0009").json()
    assert reply == {
        "discarded": ["ALT-0001", "ALT-0003"], "kept": ["ALT-0002"], "missing": ["ALT-0009"],
    }  # fmt: skip
    assert not folders[1].exists() and not folders[3].exists() and folders[2].exists()
    assert [a.id for a in rt.db.list_alerts()] == ["ALT-0002"]
    assert ("alerts_discarded", {"ids": ["ALT-0001", "ALT-0003"]}) in client.events


def test_an_empty_or_huge_list_is_refused(client):
    assert discard(client).status_code == 422
    assert discard(client, *[f"ALT-{i:04d}" for i in range(1001)]).status_code == 422


# A camera still updating the sighting ----------------------------------------------------


class StubEngine:
    model_name = "arcface_r50"


def face(score: float = 0.9) -> DetectedFace:
    return DetectedFace((20, 20, 60, 70), np.zeros((5, 2)), score, 30.0, 0.8, None)


def frame(index: int) -> Frame:
    return Frame("CAM-01", index, index * 0.2, np.full((120, 160, 3), 128, np.uint8))


def camera_watch(rt: Runtime, seen: list) -> LiveWatch:
    """A live camera's watch, as the runtime makes it, with no face models."""
    return LiveWatch(
        StubEngine(), Watchlist(), rt.db, rt.settings,
        alerts=AlertManager(rt.settings.live.alert_cooldown_s, next_number=rt._take_alert_number),
        on_alert=lambda event, alert, f, d: seen.append((event, alert.alert_id)),
        record_lock=rt._sighting_lock, discarded=rt._discarded.__contains__,
    )  # fmt: skip


def sight(watch: LiveWatch, index: int, score: float, track: int = 1):
    event, alert = watch.alerts.observe(
        "SUB-0001", "CAM-01", track, index * 0.2, score, 0.5 + index * 0.01, index,
        run=watch._alert_run,
    )  # fmt: skip
    watch._record(event, alert, frame(index), face(score))
    return event, alert


def test_a_sighting_discarded_while_the_camera_still_sees_the_person(client):
    rt = client.rt
    seen: list = []
    watch = camera_watch(rt, seen)
    event, alert = sight(watch, 0, 0.6)
    assert event is AlertEvent.RAISED
    folder = rt.evidence_root / alert.alert_id
    assert folder.exists() and rt.db.get_alert(alert.alert_id)

    assert discard(client, alert.alert_id).json()["discarded"] == [alert.alert_id]
    for i in range(1, 6):  # better and better pictures of the same appearance
        event, again = sight(watch, i, 0.6 + i * 0.05)
        assert again.alert_id == alert.alert_id and event is not AlertEvent.RAISED
    event, again = sight(watch, 6, 0.95, track=2)  # lost and found again, within the cooldown
    assert again.alert_id == alert.alert_id and event is not AlertEvent.RAISED

    assert rt.db.get_alert(alert.alert_id) is None
    assert not folder.exists()
    assert rt.db.list_alerts() == []
    assert seen == [(AlertEvent.RAISED, alert.alert_id)]  # no new alert, no update sent


def test_a_discard_waits_for_a_save_in_progress(client, monkeypatch):
    """The camera is half-way through saving a better picture when the owner discards: the
    discard waits, then removes everything; nothing comes back."""
    rt = client.rt
    watch = camera_watch(rt, [])
    _, alert = sight(watch, 0, 0.6)
    folder = rt.evidence_root / alert.alert_id

    saving, release = threading.Event(), threading.Event()
    save = watch._save

    def slow_save(*args):
        saving.set()
        release.wait(5)
        save(*args)

    monkeypatch.setattr(watch, "_save", slow_save)
    camera = threading.Thread(target=sight, args=(watch, 1, 0.9))
    camera.start()
    assert saving.wait(5)
    result: dict = {}
    owner = threading.Thread(
        target=lambda: result.update(rt.discard_alerts([alert.alert_id], "asha"))
    )
    owner.start()
    time.sleep(0.2)
    assert not result  # waiting for the save
    release.set()
    camera.join(5)
    owner.join(5)
    assert result["discarded"] == [alert.alert_id]
    assert rt.db.get_alert(alert.alert_id) is None and not folder.exists()

    sight(watch, 2, 0.95)  # the camera keeps seeing them
    assert rt.db.get_alert(alert.alert_id) is None and not folder.exists()


# Numbers are never used again -----------------------------------------------------------


def test_numbers_are_never_used_again_after_a_restart(tmp_path):
    settings = settings_in(tmp_path)
    rt = Runtime(settings)
    try:
        for _ in range(2):
            number = rt._take_alert_number()
            add_sighting(rt.db, rt.evidence_root, f"ALT-{number:04d}")
        assert rt.discard_alerts(["ALT-0002"], "asha")["discarded"] == ["ALT-0002"]  # the newest
        assert rt._take_alert_number() == 3
    finally:
        rt.shutdown()
        rt.db.close()
    again = Runtime(settings)  # restart: the newest sighting was discarded
    try:
        assert again._take_alert_number() == 4
    finally:
        again.shutdown()
        again.db.close()


def test_the_command_line_watch_never_uses_a_number_again(tmp_path):
    """A watch with its own alert manager (the command line) saves each number it gives out."""
    settings = settings_in(tmp_path)
    rt = Runtime(settings)
    try:
        watch = LiveWatch(StubEngine(), Watchlist(), rt.db, settings)
        _, alert = sight(watch, 0, 0.6)
        assert alert.alert_id == "ALT-0001" and rt.db.get_alert("ALT-0001")
        assert rt.discard_alerts(["ALT-0001"], "asha")["discarded"] == ["ALT-0001"]
    finally:
        rt.shutdown()
        rt.db.close()
    db = Database(settings.paths.resolve(settings.paths.database))  # restart
    try:
        watch = LiveWatch(StubEngine(), Watchlist(), db, settings)
        event, alert = sight(watch, 0, 0.6)
        assert event is AlertEvent.RAISED and alert.alert_id == "ALT-0002"
    finally:
        db.close()


# How long pictures are kept ---------------------------------------------------------------

T0 = datetime(2026, 11, 1, 12, 0, 0)
SECOND = timedelta(seconds=1)


def iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "spyder.db")
    yield database
    database.close()


def sighting(db: Database, root: Path, status: str = "unverified", answered: datetime = T0,
             alert_id: str = "ALT-0001") -> Path:  # fmt: skip
    folder = root / alert_id
    folder.mkdir(parents=True)
    (folder / "face.jpg").write_bytes(b"x" * 100)
    db.upsert_alert(LiveAlert(alert_id, "SUB-0001", "CAM-01", iso(T0), 0, 1, 0.5, 0.7, 0), folder)
    with db._conn:
        db._conn.execute(
            "UPDATE alerts SET status = ?, resolved_at = ?, answered_by = ?, kept_from = ?"
            " WHERE id = ?",
            (status, iso(answered) if status in ("confirmed", "rejected") else None,
             "asha" if status in ("confirmed", "rejected") else None, iso(T0), alert_id),
        )  # fmt: skip
    return folder


def clean(db: Database, root: Path, when: datetime, **storage) -> GcReport:
    report = GcReport()
    purge_evidence(db, root, StorageConfig(**storage), report, now=when)
    return report


@pytest.mark.parametrize(
    ("status", "storage", "days"),
    [
        ("rejected", {}, 1),
        ("confirmed", {"evidence_retention_days": 1}, 1),
        ("confirmed", {}, 7),
        ("confirmed", {"evidence_retention_days": 30}, 30),
    ],
)
def test_answered_pictures_go_after_their_time_and_not_before(db, tmp_path, status, storage, days):
    root = tmp_path / "evidence"
    folder = sighting(db, root, status)
    clean(db, root, T0 + timedelta(days=days), **storage)
    assert folder.exists() and not db.get_alert("ALT-0001").photos_deleted_at
    clean(db, root, T0 + timedelta(days=days) + SECOND, **storage)
    alert = db.get_alert("ALT-0001")
    assert not folder.exists() and alert.photos_deleted_at and alert.status == status


def test_someone_else_can_be_undone_until_its_pictures_go(db, tmp_path):
    root = tmp_path / "evidence"
    sighting(db, root, "rejected")
    clean(db, root, T0 + timedelta(hours=23))
    alert = db.get_alert("ALT-0001")
    db.change_answer("ALT-0001", "unverified", "asha", alert.revision, "Undo answer", "x")
    assert db.get_alert("ALT-0001").status == "unverified"


def test_an_unanswered_sighting_warns_for_3_days_then_goes(db, tmp_path):
    root = tmp_path / "evidence"
    folder = sighting(db, root)
    storage = StorageConfig()

    assert clean(db, root, T0 + timedelta(days=27)).warned == []  # not yet
    assert db.get_alert("ALT-0001").delete_warned_at is None
    warned_at = T0 + timedelta(days=27) + SECOND
    assert clean(db, root, warned_at).warned == ["ALT-0001"]
    alert = db.get_alert("ALT-0001")
    assert alert.delete_warned_at == iso(warned_at)  # the clean-up's own time
    assert deletion_day(alert.kept_from, alert.delete_warned_at, storage) == warned_at + timedelta(
        days=3
    )

    clean(db, root, T0 + timedelta(days=30) + SECOND)  # 30 days, but not 3 days of warning
    assert folder.exists() and db.get_alert("ALT-0001").status == "unverified"
    report = clean(db, root, warned_at + timedelta(days=3) + SECOND)
    assert report.unanswered == ["ALT-0001"] and not folder.exists()
    alert = db.get_alert("ALT-0001")
    assert alert.status == "unanswered" and alert.photos_deleted_at
    assert (alert.subject_id, alert.source_id, alert.raised_at) == ("SUB-0001", "CAM-01", iso(T0))


def test_pictures_are_never_deleted_without_3_days_of_warning(db, tmp_path):
    """The clean-up didn't run for weeks: the sighting is long past 30 days."""
    root = tmp_path / "evidence"
    folder = sighting(db, root)
    late = T0 + timedelta(days=40)
    report = clean(db, root, late)
    assert report.warned == ["ALT-0001"] and report.unanswered == [] and folder.exists()
    clean(db, root, late + timedelta(days=3))
    assert folder.exists()
    clean(db, root, late + timedelta(days=3) + SECOND)
    assert not folder.exists() and db.get_alert("ALT-0001").status == "unanswered"


def test_not_sure_also_counts_as_not_answered(db, tmp_path):
    root = tmp_path / "evidence"
    folder = sighting(db, root, "escalated")
    clean(db, root, T0 + timedelta(days=27, seconds=1))
    clean(db, root, T0 + timedelta(days=30, seconds=2))
    assert not folder.exists() and db.get_alert("ALT-0001").status == "unanswered"


@needs_lock
def test_unanswered_pictures_that_cant_be_deleted_stay_to_check(db, tmp_path):
    root = tmp_path / "evidence"
    folder = sighting(db, root)
    clean(db, root, T0 + timedelta(days=27, seconds=1))
    with locked(folder):
        report = clean(db, root, T0 + timedelta(days=31))
    assert report.unanswered == [] and folder.exists()
    alert = db.get_alert("ALT-0001")
    assert alert.status == "unverified" and not alert.photos_deleted_at


def test_an_undo_starts_the_time_again(client):
    """A sighting from 40 days ago is answered, then the answer is undone: its pictures don't
    go minutes later, but 30 days after the undo, after 3 days of warning."""
    rt = client.rt
    folder = add_sighting(rt.db, rt.evidence_root)
    long_ago = iso(datetime.now() - timedelta(days=40))
    with rt.db._conn:
        rt.db._conn.execute("UPDATE alerts SET raised_at = ?, kept_from = ?", (long_ago, long_ago))
    alert = client.post(
        "/api/alerts/ALT-0001/decision", json={"status": "confirmed", "revision": 0}
    ).json()
    undo = client.post("/api/alerts/ALT-0001/undo", json={"revision": alert["revision"]})
    assert undo.status_code == 200
    undone = datetime.now()

    report = rt.apply_picture_rules(now=undone + timedelta(minutes=1))
    assert report.warned == [] and report.unanswered == [] and folder.exists()
    stored = rt.db.get_alert("ALT-0001")
    assert stored.delete_warned_at is None and stored.kept_from >= iso(undone - 2 * SECOND)
    assert client.get("/api/alerts/ALT-0001").json()["pictures_delete_on"] is None

    warn_at = undone + timedelta(days=27, minutes=1)
    assert rt.apply_picture_rules(now=warn_at).warned == ["ALT-0001"]
    shown = client.get("/api/alerts/ALT-0001").json()["pictures_delete_on"]
    assert shown == iso(warn_at + timedelta(days=3))
    rt.apply_picture_rules(now=warn_at + timedelta(days=3))
    assert folder.exists()
    rt.apply_picture_rules(now=warn_at + timedelta(days=3) + SECOND)
    assert not folder.exists()
    assert client.get("/api/alerts/ALT-0001").json()["status"] == "unanswered"
    assert any(
        kind == "alert" and p["alert"]["status"] == "unanswered" for kind, p in client.events
    )  # open pages update at once


def test_an_undo_also_clears_an_earlier_warning(db, tmp_path):
    root = tmp_path / "evidence"
    sighting(db, root)
    clean(db, root, T0 + timedelta(days=28))
    assert db.get_alert("ALT-0001").delete_warned_at
    revision = db.change_answer("ALT-0001", "confirmed", "asha", 0, "Confirm", "x").revision
    db.change_answer("ALT-0001", "unverified", "asha", revision, "Undo answer", "x")
    assert db.get_alert("ALT-0001").delete_warned_at is None


def test_not_sure_does_not_start_the_time_again(db, tmp_path):
    root = tmp_path / "evidence"
    sighting(db, root)
    db.change_answer("ALT-0001", "escalated", "asha", 0, "Escalate", "x")
    assert db.get_alert("ALT-0001").kept_from == iso(T0)


# The keeping choice ------------------------------------------------------------------------


def test_the_keeping_choice_is_saved_logged_and_backed_up(tmp_path):
    settings = settings_in(tmp_path)
    with LocalClient(create_app(settings, warm_up=False)) as c:
        owner = signed_in(c, "asha")
        reply = owner.put("/api/settings", json={"confirmed_days": 30})
        assert reply.status_code == 200 and reply.json()["confirmed_days"] == 30
        assert c.app.state.runtime.settings.storage.evidence_retention_days == 30
        entry = c.app.state.runtime.db.audit_log()[0]
        assert (entry.operator, entry.action, entry.outcome) == (
            "asha", "Settings", "confirmed_days=30",
        )  # fmt: skip
        for wrong in (0, 2, 14, 31, "a week"):
            assert owner.put("/api/settings", json={"confirmed_days": wrong}).status_code == 422
        sam = another(c, "sam", "staff")
        assert sam.put("/api/settings", json={"confirmed_days": 1}).status_code == 403
        assert c.app.state.runtime.settings.storage.evidence_retention_days == 30
        path = saved_settings_path(c.app.state.runtime.settings)
        assert json.loads(path.read_text())["confirmed_days"] == 30
        assert path.name in FILES  # backups include it
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:  # restart
        assert c.app.state.runtime.settings_payload()["confirmed_days"] == 30


def test_a_keeping_change_doesnt_restart_the_cameras(client, monkeypatch):
    restarts: list = []
    monkeypatch.setattr(client.rt, "_restart_sources", lambda **k: restarts.append(k))
    assert client.put("/api/settings", json={"confirmed_days": 1}).status_code == 200
    assert restarts == []


# The upgrade ---------------------------------------------------------------------------------


def test_a_version_10_database_is_upgraded_with_nothing_lost(tmp_path):
    path = tmp_path / "data" / "spyder.db"
    path.parent.mkdir()
    make_current_release_database(path, tmp_path)
    Database(path, upgrades=UPGRADES[:8]).close()  # version 10
    assert version_of(path) == 10
    before = all_rows(path)

    started = iso(datetime.now() - SECOND)
    db = Database(path)
    try:
        assert version_of(path) == 11 and db.upgrade_copy is not None
        after = all_rows(path)
        assert after.pop("numbers") == [("alert", 1)]
        assert {n: r for n, r in after.items() if n != "alerts"} == {
            n: r for n, r in before.items() if n != "alerts"
        }
        assert [row[:-2] for row in after["alerts"]] == before["alerts"]  # two new columns
        alert = db.get_alert("ALT-0001")
        assert alert.kept_from >= started and alert.delete_warned_at is None  # time starts now
        assert db.next_alert_number() == 2
    finally:
        db.close()
