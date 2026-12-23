import sqlite3

import numpy as np
import pytest

from spyderweb.storage.db import Database, SchemaError
from spyderweb.types import Template
from spyderweb.watch.alerts import LiveAlert


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "spyder.db")
    yield database
    database.close()


def add(db: Database, subject_id: str = "SUB-0001", **kwargs):
    return db.add_subject(subject_id, "Test A", "op.test", 0.8, [], **kwargs)


def test_subject_ids_increment(db):
    assert db.next_subject_id() == "SUB-0001"
    add(db)
    assert db.next_subject_id() == "SUB-0002"


def enrol(db: Database) -> str:
    """What enrolment does with the database: take the next ID, store, log it."""
    subject_id = db.next_subject_id()
    add(db, subject_id)
    db.log("op.test", "Add subject", subject_id, "Enrolled from 1 photo(s)")
    return subject_id


def alert_for(subject_id: str, alert_id: str = "ALT-0001") -> LiveAlert:
    return LiveAlert(alert_id, subject_id, "CAM-01", "2026-01-01T09:00:00", 0, 0, 0.6, 0.8, 0)


@pytest.mark.parametrize("with_alert", [False, True])
def test_id_of_a_deleted_newest_subject_is_never_issued_again(tmp_path, with_alert):
    path = tmp_path / "spyder.db"
    db = Database(path)
    assert [enrol(db), enrol(db)] == ["SUB-0001", "SUB-0002"]
    if with_alert:
        db.upsert_alert(alert_for("SUB-0002"), tmp_path / "evidence" / "ALT-0001")
    db.delete_subject("SUB-0002")  # the newest

    assert db.next_subject_id() == "SUB-0003"
    db.close()

    db = Database(path)  # also after a restart
    new_id = enrol(db)
    assert new_id == "SUB-0003"
    assert [a.id for a in db.list_alerts() if a.subject_id == new_id] == []
    assert len(db.list_alerts()) == int(with_alert)  # the old alert is kept
    db.close()


def test_quick_scans_and_placeholders_do_not_affect_subject_ids(db, tmp_path):
    enrol(db)
    db.upsert_alert(alert_for("QS-0A1B99"), tmp_path / "evidence" / "ALT-0001")
    for subject in ["QS-000123", "—", "(unsaved photo)", "SUB-", "SUB-12x", "sub-0050"]:
        db.log("op.test", "Quick scan", subject, "")
    assert db.next_subject_id() == "SUB-0002"


def test_templates_are_stored_per_model(db):
    add(db, tags=["demo"])
    arc = Template("SUB-0001", "arcface_r50", 1, 1, np.full(512, 1 / np.sqrt(512), np.float32))
    sface = Template("SUB-0001", "sface", 1, 1, np.full(128, 1 / np.sqrt(128), np.float32))
    db.save_template(arc)
    db.save_template(sface)

    assert db.get_subject("SUB-0001").tags == ["demo"]
    assert db.get_template("SUB-0001", "arcface_r50").vector.shape == (512,)
    assert db.get_template("SUB-0001", "sface").vector.shape == (128,)
    assert db.get_template("SUB-0001", "adaface_ir101") is None


def test_deleting_a_subject_deletes_its_templates(db):
    add(db)
    db.save_template(Template("SUB-0001", "sface", 1, 1, np.ones(128, np.float32)))
    db.delete_subject("SUB-0001")
    assert db.get_template("SUB-0001", "sface") is None


def test_recordings_are_registered_once(db, tmp_path):
    first = db.add_recording(tmp_path / "a.mp4", "Corridor", "CAM-01", 42.0)
    again = db.add_recording(tmp_path / "a.mp4", "Corridor", "CAM-01", 42.0)
    assert first.id == again.id == "REC-0001"
    assert len(db.list_recordings()) == 1


def test_audit_log_is_append_only(db):
    db.log("op.test", "Search", "SUB-0001", "no match")
    assert db.audit_log()[0].outcome == "no match"
    with pytest.raises(sqlite3.IntegrityError):
        db._conn.execute("DELETE FROM audit")


def test_old_schema_is_refused(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE subjects (id TEXT)")
    conn.commit()
    conn.close()
    with pytest.raises(SchemaError):
        Database(path)
