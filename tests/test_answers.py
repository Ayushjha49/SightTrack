"""Answers save straight away and can be undone, but only the answer the person saw, and
only while the sighting's photos still exist."""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

import pytest

from spyderweb.api.app import create_app
from spyderweb.config import StorageConfig
from spyderweb.storage.db import (
    UPGRADES,
    AnswerConflictError,
    Database,
    PhotosGoneError,
)
from spyderweb.storage.gc import run_gc
from spyderweb.watch.alerts import LiveAlert
from test_api import LocalClient, another, settings_in, signed_in

LONG_AGO = "2020-01-01T00:00:00"


def alert(alert_id: str) -> LiveAlert:
    return LiveAlert(alert_id, "SUB-0001", "CAM-01", "2026-12-20T10:00:00", 0, 1, 0.5, 0.7, 0)


def add_sighting(db: Database, evidence_root: Path, alert_id: str = "ALT-0001") -> Path:
    folder = evidence_root / alert_id
    folder.mkdir(parents=True)
    (folder / "face.jpg").write_bytes(b"x" * 100)
    (folder / "frame.jpg").write_bytes(b"x" * 100)
    db.upsert_alert(alert(alert_id), folder)
    return folder


def answered_long_ago(db: Database, alert_id: str) -> None:
    with db._conn:
        db._conn.execute("UPDATE alerts SET resolved_at = ? WHERE id = ?", (LONG_AGO, alert_id))


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        rt = c.app.state.runtime
        c.rt = rt
        c.folder = add_sighting(rt.db, rt.evidence_root)
        c.ben = another(c, "ben")
        yield signed_in(c, "asha")


def answer(client, status: str, revision: int, who=None, alert_id="ALT-0001"):
    """`who` is the browser answering; asha's (`client`) unless given."""
    return (who or client).post(
        f"/api/alerts/{alert_id}/decision", json={"status": status, "revision": revision}
    )


def undo(client, revision: int, who=None, alert_id="ALT-0001"):
    return (who or client).post(f"/api/alerts/{alert_id}/undo", json={"revision": revision})


def test_an_answer_saves_who_and_when_and_can_be_undone(client):
    first = client.get("/api/alerts/ALT-0001").json()
    assert first["revision"] == 0 and first["answered_by"] is None

    saved = answer(client, "confirmed", 0)
    assert saved.status_code == 200
    body = saved.json()
    assert body["status"] == "confirmed" and body["answered_by"] == "asha"
    assert body["answered_at"] and body["revision"] == 1 and not body["photos_deleted"]

    undone = undo(client, 1)
    assert undone.status_code == 200
    body = undone.json()
    assert body["status"] == "unverified" and body["answered_by"] is None
    assert body["answered_at"] is None and body["revision"] == 2

    again = answer(client, "rejected", 2, who=client.ben)  # "Change answer", then a new answer
    assert again.json()["status"] == "rejected" and again.json()["answered_by"] == "ben"

    log = [(e["operator"], e["action"], e["outcome"]) for e in client.get("/api/audit").json()]
    assert log[:3] == [
        ("ben", "Reject", "ALT-0001 rejected"),
        ("asha", "Undo answer", "ALT-0001 confirmed → to check"),
        ("asha", "Confirm", "ALT-0001 confirmed"),
    ]


def test_not_sure_then_an_answer_then_undo(client):
    assert answer(client, "escalated", 0).json()["status"] == "escalated"
    assert answer(client, "confirmed", 1).json()["status"] == "confirmed"
    assert undo(client, 2).json()["status"] == "unverified"
    assert answer(client, "escalated", 2).status_code == 409  # stale: it is at 3 now


def test_a_sighting_in_to_check_cannot_be_undone(client):
    refused = undo(client, 0)
    assert refused.status_code == 409
    assert "Someone else changed this sighting" in refused.json()["detail"]


def test_two_people_answering_at_the_same_moment(client):
    start = threading.Barrier(2)
    results: dict[str, int] = {}

    def go(name, status, who):
        start.wait()
        results[name] = answer(client, status, 0, who=who).status_code

    threads = [
        threading.Thread(target=go, args=("asha", "confirmed", client)),
        threading.Thread(target=go, args=("ben", "rejected", client.ben)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results.values()) == [200, 409]
    winner = "asha" if results["asha"] == 200 else "ben"
    now = client.get("/api/alerts/ALT-0001").json()
    assert now["answered_by"] == winner and now["revision"] == 1
    answers = [e for e in client.get("/api/audit").json() if e["action"] in ("Confirm", "Reject")]
    assert [e["operator"] for e in answers] == [winner]  # the refused one is not logged


def test_the_refusal_says_what_the_sighting_is_now(client):
    answer(client, "confirmed", 0, who=client.ben)
    refused = answer(client, "rejected", 0)
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Someone else changed this sighting a moment ago, so your change wasn’t saved. "
        "It is now answered “It’s them” by ben."
    )


def test_two_people_undoing_at_the_same_moment(client):
    answer(client, "confirmed", 0)
    start = threading.Barrier(2)
    codes: list[int] = []

    def go(who):
        start.wait()
        codes.append(undo(client, 1, who=who).status_code)

    threads = [threading.Thread(target=go, args=(h,)) for h in (client, client.ben)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(codes) == [200, 409]
    assert client.get("/api/alerts/ALT-0001").json()["revision"] == 2
    undos = [e for e in client.get("/api/audit").json() if e["action"] == "Undo answer"]
    assert len(undos) == 1


def test_an_undo_never_undoes_a_newer_answer(client):
    answer(client, "confirmed", 0)  # asha answers; ben's screen shows revision 1
    undo(client, 1)  # asha undoes
    answer(client, "rejected", 2)  # and answers again
    late = undo(client, 1, who=client.ben)  # ben's undo is for the answer he saw
    assert late.status_code == 409
    now = client.get("/api/alerts/ALT-0001").json()
    assert now["status"] == "rejected" and now["answered_by"] == "asha"


def test_an_undo_after_the_photos_are_gone_is_refused(client):
    rt = client.rt
    answer(client, "confirmed", 0)
    answered_long_ago(rt.db, "ALT-0001")
    report = run_gc(rt.db, rt.data_dir, rt.data_dir / "cache", StorageConfig())
    assert report.evidence == 1 and not client.folder.exists()

    now = client.get("/api/alerts/ALT-0001").json()
    assert now["photos_deleted"] and now["status"] == "confirmed"
    refused = undo(client, now["revision"])
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "The pictures of this sighting have been deleted, so the answer can’t be changed any more."
    )
    assert client.get("/api/alerts/ALT-0001").json()["status"] == "confirmed"


def test_photos_deleted_some_other_way_also_stop_an_undo(client):
    answer(client, "rejected", 0)
    for f in client.folder.iterdir():
        f.unlink()
    client.folder.rmdir()
    assert undo(client, 1).status_code == 409
    assert client.get("/api/alerts/ALT-0001").json()["photos_deleted"]


def test_the_clean_up_marks_answered_sightings_whose_photos_were_already_deleted(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    evidence = tmp_path / "evidence"
    add_sighting(db, evidence, "ALT-0001")
    add_sighting(db, evidence, "ALT-0002")
    db.change_answer("ALT-0001", "confirmed", "asha", 0, "Confirm", "ALT-0001 confirmed")
    for alert_id in ("ALT-0001", "ALT-0002"):
        for f in (evidence / alert_id).iterdir():
            f.unlink()
        (evidence / alert_id).rmdir()
    run_gc(db, tmp_path, tmp_path / "cache", StorageConfig())
    assert db.get_alert("ALT-0001").photos_deleted_at is not None
    assert db.get_alert("ALT-0002").photos_deleted_at is None  # still to check: left alone
    db.close()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can delete from a locked folder")
def test_photos_that_cannot_be_deleted_keep_the_answer_changeable(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    folder = add_sighting(db, tmp_path / "evidence")
    db.change_answer("ALT-0001", "confirmed", "asha", 0, "Confirm", "ALT-0001 confirmed")
    answered_long_ago(db, "ALT-0001")
    folder.chmod(0o500)  # its files can't be deleted
    try:
        report = run_gc(db, tmp_path, tmp_path / "cache", StorageConfig())
    finally:
        folder.chmod(0o700)
    assert report.failed == 1 and folder.exists()
    assert db.get_alert("ALT-0001").photos_deleted_at is None
    undone = db.change_answer("ALT-0001", "unverified", "asha", 1, "Undo answer", "x")
    assert undone.status == "unverified"
    db.close()


def race_clean_up_and_undo(data: Path, cache: Path) -> None:
    db = Database(data / "db.sqlite")
    folder = add_sighting(db, data / "evidence")
    db.change_answer("ALT-0001", "confirmed", "asha", 0, "Confirm", "x")
    answered_long_ago(db, "ALT-0001")
    start = threading.Barrier(2)
    outcome: list[str] = []

    def clean():
        start.wait()
        run_gc(db, data, cache, StorageConfig())

    def undo_it():
        start.wait()
        try:
            db.change_answer("ALT-0001", "unverified", "ben", 1, "Undo answer", "x")
            outcome.append("undone")
        except PhotosGoneError:
            outcome.append("refused")

    threads = [threading.Thread(target=clean), threading.Thread(target=undo_it)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    final = db.get_alert("ALT-0001")
    db.close()
    if outcome == ["undone"]:
        assert final.status == "unverified" and folder.exists()
        assert final.photos_deleted_at is None
    else:
        assert outcome == ["refused"]
        assert final.status == "confirmed" and final.photos_deleted_at is not None
        assert not folder.exists()


def test_the_clean_up_and_an_undo_at_the_same_moment(tmp_path):
    """Either the undo wins and the photos stay, or the clean-up wins and the undo is
    refused. Never an undone sighting without photos."""
    for attempt in range(20):
        race_clean_up_and_undo(tmp_path / f"run{attempt}", tmp_path / "cache")


def test_change_answer_checks_and_changes_in_one_step(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    add_sighting(db, tmp_path / "evidence")
    db.change_answer("ALT-0001", "confirmed", "asha", 0, "Confirm", "x")
    with pytest.raises(AnswerConflictError):
        db.change_answer("ALT-0001", "rejected", "ben", 0, "Reject", "x")
    with pytest.raises(KeyError):
        db.change_answer("ALT-9999", "rejected", "ben", 0, "Reject", "x")
    with pytest.raises(ValueError):
        db.change_answer("ALT-0001", "maybe", "ben", 1, "?", "x")
    db.close()


def test_older_answers_have_no_name_after_the_upgrade(tmp_path):
    path = tmp_path / "spyder.db"
    old = Database(path, upgrades=UPGRADES[:2])  # version 4, before answers could be undone
    with old._conn:  # as version 4 wrote it (today's upsert_alert knows newer columns)
        old._conn.execute(
            "INSERT INTO alerts (id, subject_id, source_id, raised_at, updated_at, best_score,"
            " best_quality, frames_seen, in_view_s, evidence_dir) VALUES ('ALT-0001',"
            " 'SUB-0001', 'CAM-01', ?, ?, 0.6, 0.8, 3, 1.0, ?)",
            (LONG_AGO, LONG_AGO, str(tmp_path / "evidence" / "ALT-0001")),
        )
    old.set_alert_status("ALT-0001", "confirmed")
    old.log("op.anna", "Confirm", "SUB-0001", "ALT-0001 confirmed")
    old.close()

    db = Database(path)
    stored = db.get_alert("ALT-0001")
    assert stored.status == "confirmed" and stored.resolved_at
    assert stored.answered_by is None and stored.revision == 0  # "not recorded", not guessed
    assert [e.action for e in db.audit_log()] == ["Confirm"]
    db.close()
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 1
