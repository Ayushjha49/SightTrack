"""Consent is given explicitly and recorded by the server; people can be edited.

Most of these run without face models: consent is checked before any model is used.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pytest
import yaml
from typer.testing import CliRunner

from spyderweb.api.app import create_app
from spyderweb.api.runtime import QuickScan
from spyderweb.cli import app as cli_app
from spyderweb.enrolment.service import ConsentRequiredError, enrol_subject
from spyderweb.storage.db import Database
from spyderweb.types import Template
from test_api import HAVE_MODELS, LocalClient, sample_media, settings_in, signed_in, upload
from test_db_upgrades import make_v2_database

PHOTO = b"\xff\xd8\xff\xe0" + b"0" * 64  # never decoded: refused before that


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        yield signed_in(c)


@pytest.fixture
def rt(client):
    return client.app.state.runtime


def published(rt, monkeypatch) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    publish = rt.bus.publish

    def record(event_type, /, **payload):
        events.append((event_type, payload))
        publish(event_type, **payload)

    monkeypatch.setattr(rt.bus, "publish", record)
    return events


def add_person(rt, name="Bina Maharjan", consent_by=None) -> str:
    subject_id = rt.db.next_subject_id()
    rt.db.add_subject(
        subject_id, name, "op.anna", 0.7, [], "Bee", "Met at reception", ["visitor"],
        consent_by=consent_by,
    )  # fmt: skip
    return subject_id


def nothing_saved(rt, tmp_path: Path) -> None:
    assert rt.db.list_subjects() == []
    assert not (tmp_path / "data" / "subjects").exists()
    assert "Add subject" not in [e.action for e in rt.db.audit_log()]


# Adding a person needs consent -----------------------------------------------------------


@pytest.mark.parametrize("form", [{"name": "A"}, {"name": "A", "consent": "false"}])
def test_adding_a_person_without_consent_is_refused_and_saves_nothing(client, rt, tmp_path, form):
    response = client.post(
        "/api/subjects",
        files={"photo": ("a.jpg", PHOTO, "image/jpeg")},
        data=form,
    )
    assert response.status_code == 422
    assert "Consent is needed" in response.json()["detail"]
    nothing_saved(rt, tmp_path)


def test_saving_a_quick_look_photo_without_consent_is_refused(client, rt, tmp_path):
    photo = tmp_path / "quick.jpg"
    photo.write_bytes(PHOTO)
    template = Template("QS-ABC123", "arcface_r50", 1, 1, np.ones(512, np.float32))
    rt.quick_scans["QS-ABC123"] = QuickScan("QS-ABC123", template, photo, 0.5, "now", "op.anna")

    response = client.post("/api/quickscans/QS-ABC123/save", data={"name": "Someone"})
    assert response.status_code == 422 and "Consent is needed" in response.json()["detail"]
    assert "QS-ABC123" in rt.quick_scans and photo.exists()  # still there, still looking
    nothing_saved(rt, tmp_path)


def test_enrolment_without_consent_writes_nothing(tmp_path):
    db = Database(tmp_path / "spyder.db")
    with pytest.raises(ConsentRequiredError):
        # No engine is needed: consent is checked before anything else.
        enrol_subject(None, db, None, [tmp_path / "x.jpg"], "A", "op.anna", consent=False)  # type: ignore[arg-type]
    assert db.list_subjects() == [] and db.audit_log() == []
    db.close()


def test_command_line_enrol_without_consent_saves_nothing(tmp_path):
    settings = settings_in(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump({"paths": settings.paths.model_dump(mode="json")}))
    photo = tmp_path / "a.jpg"
    photo.write_bytes(PHOTO)

    result = CliRunner().invoke(
        cli_app, ["enrol", str(photo), "--name", "A", "--config", str(config)]
    )
    assert result.exit_code == 1 and "Consent is needed" in result.output
    assert not (tmp_path / "data").exists()  # not even a database file


@pytest.mark.skipif(not HAVE_MODELS, reason="face models not downloaded")
def test_consent_is_recorded_by_the_server_when_a_person_is_added(client, tmp_path):
    reference, _ = sample_media(tmp_path)
    person = upload(
        client, "/api/subjects", "photo", reference, "image/jpeg", name="Sample A", consent="true"
    )
    assert person["consent_by"] == "op.test" and person["consent_at"]
    assert "Consent confirmed" not in person["notes"]  # no longer written into the notes


# People saved before consent was recorded ------------------------------------------------


def test_people_from_before_have_no_consent_and_stay_watched(tmp_path):
    path = make_v2_database(tmp_path / "spyder.db")
    db = Database(path)
    people = db.list_subjects()
    assert people and all(p.consent_by is None and p.consent_at is None for p in people)
    assert all("Met at reception" in p.notes or p.notes == "" for p in people)  # notes untouched
    db.close()


def test_recording_consent_for_someone_saved_before(client, rt, monkeypatch):
    subject_id = add_person(rt)
    events = published(rt, monkeypatch)
    before = client.get(f"/api/subjects/{subject_id}").json()
    assert before["consent_by"] is None and before["consent_at"] is None

    after = client.post(f"/api/subjects/{subject_id}/consent")
    assert after.status_code == 200
    assert after.json()["consent_by"] == "op.test" and after.json()["consent_at"]
    assert ("subject", {"action": "updated", "id": subject_id}) in events
    log = rt.db.audit_log()[0]
    assert (log.operator, log.action, log.subject) == ("op.test", "Record consent", subject_id)

    again = client.post(f"/api/subjects/{subject_id}/consent")
    assert again.status_code == 409  # the first record stays as it was
    assert (
        client.get(f"/api/subjects/{subject_id}").json()["consent_at"] == after.json()["consent_at"]
    )


# Editing a person ------------------------------------------------------------------------


def test_editing_a_person_changes_only_their_details(client, rt, monkeypatch):
    subject_id = add_person(rt, consent_by="op.anna")
    original = rt.db.get_subject(subject_id)
    events = published(rt, monkeypatch)

    response = client.patch(
        f"/api/subjects/{subject_id}",
        json={
            "name": " Bina Maharjan-Shrestha ",
            "notes": "Secret note 42",
            "tags": ["a", " b ", ""],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "Bina Maharjan-Shrestha" and body["notes"] == "Secret note 42"
    assert body["tags"] == ["a", "b"] and body["alias"] == "Bee"

    person = rt.db.get_subject(subject_id)
    assert (person.photos, person.quality, person.consent_by, person.consent_at) == (
        original.photos, original.quality, original.consent_by, original.consent_at,
    )  # fmt: skip
    assert ("subject", {"action": "updated", "id": subject_id}) in events  # other windows reload

    log = rt.db.audit_log()[0]
    assert log.action == "Edit subject" and log.outcome == "Changed name, notes, tags"
    for value in ("Bina Maharjan", "Secret note 42", "Met at reception"):
        assert value not in log.outcome  # never the old or new values


def test_a_person_needs_a_name(client, rt):
    subject_id = add_person(rt)
    for name in ("", "   "):
        response = client.patch(f"/api/subjects/{subject_id}", json={"name": name})
        assert response.status_code == 422
    assert rt.db.get_subject(subject_id).name == "Bina Maharjan"
    assert "Edit subject" not in [e.action for e in rt.db.audit_log()]


def test_an_edit_that_changes_nothing_is_not_logged(client, rt):
    subject_id = add_person(rt)
    response = client.patch(f"/api/subjects/{subject_id}", json={"name": "Bina Maharjan"})
    assert response.status_code == 200
    assert "Edit subject" not in [e.action for e in rt.db.audit_log()]


def test_only_details_can_be_edited(tmp_path):
    db = Database(tmp_path / "spyder.db")
    db.add_subject("SUB-0001", "A", "op", 0.5, [])
    with pytest.raises(ValueError):
        db.update_subject("SUB-0001", consent_by="someone")
    with pytest.raises(ValueError):
        db.update_subject("SUB-0001", photos=["x.jpg"])
    db.close()


def test_editing_someone_unknown_is_not_found(client):
    assert client.patch("/api/subjects/SUB-9999", json={"name": "X"}).status_code == 404
    assert client.post("/api/subjects/SUB-9999/consent").status_code == 404


def test_the_consent_columns_are_added_by_the_upgrade(tmp_path):
    path = make_v2_database(tmp_path / "spyder.db")
    Database(path).close()
    conn = sqlite3.connect(path)
    columns = [r[1] for r in conn.execute("PRAGMA table_info(subjects)")]
    conn.close()
    assert columns[-2:] == ["consent_by", "consent_at"]
