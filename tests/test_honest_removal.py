"""Removing a person or a quick look deletes the photos first, and says so if it can't.

A photo that can't be deleted is made with a folder this user can't change (chmod), as a
full disk, a locked file or a read-only data folder would do. No face models are used.
"""

from __future__ import annotations

import os
import shutil
import stat
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

from spyderweb.api.app import create_app
from spyderweb.api.runtime import QuickScan
from spyderweb.storage.db import store_reference_photos
from spyderweb.types import Template
from test_api import LocalClient, settings_in, signed_in

PHOTO = b"\xff\xd8\xff\xe0" + b"0" * 64

pytestmark = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can delete anything"
)


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        yield signed_in(c)


@pytest.fixture
def rt(client):
    return client.app.state.runtime


@contextmanager
def locked(folder: Path):
    """Nothing in the folder can be deleted while this lasts."""
    folder.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        yield
    finally:
        folder.chmod(stat.S_IRWXU)


def template(template_id: str) -> Template:
    return Template(template_id, "arcface_r50", 1, 1, np.ones(512, np.float32))


def add_person(rt, tmp_path: Path, name="Bina Maharjan") -> str:
    upload = tmp_path / "upload.jpg"
    upload.write_bytes(PHOTO)
    subject_id = rt.db.next_subject_id()
    photos = store_reference_photos(rt.data_dir, subject_id, [upload])
    rt.db.add_subject(subject_id, name, "op.anna", 0.7, photos, consent_by="op.anna")
    rt.watchlist.arm(template(subject_id))
    return subject_id


def add_quick_look(rt, tmp_path: Path, qs_id="QS-ABC123") -> Path:
    folder = rt.data_dir / "quickscans"
    folder.mkdir(parents=True, exist_ok=True)
    photo = folder / f"{qs_id}.jpg"
    photo.write_bytes(PHOTO)
    rt.quick_scans[qs_id] = QuickScan(qs_id, template(qs_id), photo, 0.5, "now", "op.anna")
    rt.watchlist.arm(template(qs_id))
    return photo


def watched(rt, template_id: str) -> bool:
    return template_id in rt.watchlist.armed_ids


def test_removing_a_person_deletes_their_photos_first(client, rt, tmp_path):
    subject_id = add_person(rt, tmp_path)
    folder = rt.data_dir / "subjects" / subject_id
    assert client.delete(f"/api/subjects/{subject_id}").status_code == 204
    assert not folder.exists()
    assert rt.db.get_subject(subject_id) is None and not watched(rt, subject_id)


def test_a_person_whose_photo_cant_be_deleted_is_kept_and_still_watched(client, rt, tmp_path):
    subject_id = add_person(rt, tmp_path)
    folder = rt.data_dir / "subjects" / subject_id
    with locked(folder):
        response = client.delete(f"/api/subjects/{subject_id}")
    assert response.status_code == 409
    message = response.json()["detail"]
    assert "Couldn't delete the saved photos of Bina Maharjan" in message
    assert "Try again" in message
    assert rt.db.get_subject(subject_id) is not None
    assert watched(rt, subject_id)
    assert any(folder.iterdir())
    failed = rt.db.audit_log()[0]
    assert (failed.action, failed.subject) == ("Delete subject failed", subject_id)
    assert "Bina" not in failed.outcome  # the log names the ID, not the person

    # Trying again once the folder can be changed works.
    assert client.delete(f"/api/subjects/{subject_id}").status_code == 204
    assert not folder.exists() and rt.db.get_subject(subject_id) is None


def test_a_failed_rmtree_that_leaves_nothing_behind_still_counts(client, rt, tmp_path, monkeypatch):
    """Only what is left on disk decides: an error about something already gone is fine."""
    subject_id = add_person(rt, tmp_path)
    real = shutil.rmtree

    def rmtree_then_complain(path, *args, **kwargs):
        real(path)
        raise OSError("already gone")

    monkeypatch.setattr(shutil, "rmtree", rmtree_then_complain)
    assert client.delete(f"/api/subjects/{subject_id}").status_code == 204


def test_a_quick_look_photo_that_cant_be_deleted_keeps_the_quick_look(client, rt, tmp_path):
    photo = add_quick_look(rt, tmp_path)
    with locked(photo.parent):
        response = client.delete("/api/quickscans/QS-ABC123")
    assert response.status_code == 409
    assert "Couldn't delete the quick look photo" in response.json()["detail"]
    assert photo.exists() and "QS-ABC123" in rt.quick_scans and watched(rt, "QS-ABC123")
    assert "photo not deleted" in rt.db.audit_log()[0].outcome

    assert client.delete("/api/quickscans/QS-ABC123").status_code == 204
    assert not photo.exists() and "QS-ABC123" not in rt.quick_scans
    assert not watched(rt, "QS-ABC123")


def test_saving_a_quick_look_whose_photo_cant_be_deleted(client, rt, tmp_path, monkeypatch):
    """The person is saved; the quick look goes on, and the answer says why."""
    photo = add_quick_look(rt, tmp_path)

    def enrol(photo, name, operator, *args, **kwargs):
        subject_id = add_person(rt, tmp_path, name)
        return rt.db.get_subject(subject_id)

    monkeypatch.setattr(rt, "enrol", enrol)
    with locked(photo.parent):
        response = client.post(
            "/api/quickscans/QS-ABC123/save",
            data={"name": "Someone", "consent": "true"},
        )
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Someone"
    assert "Couldn't delete the quick look photo" in body["quick_look_problem"]
    assert "QS-ABC123" in rt.quick_scans and photo.exists()


def test_saving_a_quick_look_normally_reports_no_problem(client, rt, tmp_path, monkeypatch):
    photo = add_quick_look(rt, tmp_path)
    monkeypatch.setattr(
        rt, "enrol", lambda *a, **k: rt.db.get_subject(add_person(rt, tmp_path, "Someone"))
    )
    response = client.post(
        "/api/quickscans/QS-ABC123/save",
        data={"name": "Someone", "consent": "true"},
    )
    assert response.json()["quick_look_problem"] == ""
    assert not photo.exists() and "QS-ABC123" not in rt.quick_scans
