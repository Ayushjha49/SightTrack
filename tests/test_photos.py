"""Up to 5 photos per person: one face each, built into new face data before anything is
saved, and removed honestly. If any step fails, everything stays as it was.

No face models are loaded. A stand-in engine reads each test photo's colour as whose face it
is (similar colours: the same person) and its shape as how many faces it shows.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path

import cv2
import numpy as np
import pytest

import spyderweb.api.runtime as runtime_module
import spyderweb.enrolment.service as service_module
from spyderweb.api.app import create_app
from spyderweb.enrolment.template import NoFaceError
from spyderweb.storage.db import UPGRADES, Database
from spyderweb.types import Template
from test_api import LocalClient, settings_in, signed_in

RED, RED2, PINK, BLUE = (40, 40, 230), (50, 30, 220), (90, 80, 240), (230, 40, 40)  # BGR


def photo(path: Path, colour=RED, faces: int = 1) -> Path:
    """A small JPEG: its colour stands for whose face it is; 0 faces is grey, 2 is wide."""
    if faces == 0:
        colour = (128, 128, 128)
    width = 96 if faces == 2 else 64
    image = np.zeros((64, width, 3), np.uint8)
    image[:] = colour
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image)
    return path


def vector_of(image: np.ndarray) -> np.ndarray:
    v = image.reshape(-1, 3).mean(axis=0) - 128.0
    return (v / np.linalg.norm(v)).astype(np.float32)


def fake_build_template(engine, images, k_views, template_id, model_name):
    for i, image in enumerate(images):
        if image is None or image.size == 0:
            raise NoFaceError(f"No face found in reference photo {i + 1}")
    mean = np.mean([vector_of(i) for i in images], axis=0)
    vector = (mean / np.linalg.norm(mean)).astype(np.float32)
    return Template(template_id, model_name, len(images), k_views, vector), 0.7


class FakeDetector:
    def detect(self, image):
        h, w = image.shape[:2]
        if int(image[0, 0, 0]) == int(image[0, 0, 1]) == int(image[0, 0, 2]):
            return []
        return [object(), object()] if w > 80 else [object()]


class FakeEngine:
    model_name = "arcface_r50"
    detector = FakeDetector()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_module, "build_template", fake_build_template)
    monkeypatch.setattr(service_module, "build_template", fake_build_template)
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        rt = c.app.state.runtime
        rt._engine = FakeEngine()
        c.rt, c.tmp = rt, tmp_path
        c.person = add_person(rt, tmp_path, "SUB-0001", consent=True)
        yield signed_in(c, "asha")


def add_person(rt, tmp_path: Path, subject_id: str, consent: bool) -> str:
    folder = rt.data_dir / "subjects" / subject_id
    first = photo(folder / "ref_1.jpg", RED)
    rt.db.add_subject(subject_id, "Bina Maharjan", "asha", 0.7, [first],
                      consent_by="asha" if consent else None)  # fmt: skip
    template, _ = fake_build_template(None, [cv2.imread(str(first))], 1, subject_id, "arcface_r50")
    rt.db.save_template(template)
    rt.watchlist.arm(template)
    return subject_id


def upload(client, colour=RED2, faces: int = 1, confirm: bool | None = None, name="new.jpg"):
    path = photo(client.tmp / "uploads" / name, colour, faces)
    data = {} if confirm is None else {"confirm": str(confirm).lower()}
    with path.open("rb") as f:
        return client.post(
            "/api/subjects/SUB-0001/photos",
            files={"photo": (name, f, "image/jpeg")}, data=data
        )  # fmt: skip


def state(client) -> dict:
    """Everything that must stay the same when a change fails."""
    rt = client.rt
    folder = rt.data_dir / "subjects" / "SUB-0001"
    templates = rt.db._conn.execute(
        "SELECT model, n_photos, vector FROM templates WHERE subject_id = 'SUB-0001' ORDER BY model"
    ).fetchall()
    i = rt.watchlist.armed_ids.index("SUB-0001")
    return {
        "photos": [(p.id, p.path, p.main) for p in rt.db.list_photos("SUB-0001")],
        "files": sorted(f.name for f in folder.iterdir()),
        "templates": [tuple(t) for t in templates],
        "quality": rt.db.get_subject("SUB-0001").quality,
        "watching": rt.watchlist._matrix[i].tobytes(),
    }


def actions(client) -> list[str]:
    return [e["action"] for e in client.get("/api/audit").json()]


def test_adding_a_photo_rebuilds_the_face_data_from_all_photos(client):
    rt = client.rt
    other = Template("SUB-0001", "sface", 1, 1, np.ones(4, np.float32) / 2)
    rt.db.save_template(other)  # face data made for another model
    before = state(client)

    added = upload(client)
    assert added.status_code == 200, added.text
    body = added.json()
    assert body["photos"] == 2 and body["max_photos"] == 5
    first, second = body["photo_list"]
    assert first["main"] and not second["main"] and second["id"] > first["id"]
    assert second["added_by"] == "asha"

    after = state(client)
    assert after["templates"][0][0] == "arcface_r50" and after["templates"][0][1] == 2
    assert [t[0] for t in after["templates"]] == ["arcface_r50"]  # sface data removed
    assert after["watching"] != before["watching"]  # watched for with the new face data
    assert len(after["files"]) == 2
    assert actions(client)[0] == "Add photo"
    new_file = client.get(f"/api/subjects/SUB-0001/photos/{second['id']}")
    assert new_file.status_code == 200 and new_file.headers["content-type"] == "image/jpeg"


def test_at_most_five_photos(client):
    for n in range(4):
        assert upload(client, name=f"p{n}.jpg").status_code == 200
    sixth = upload(client, name="p6.jpg")
    assert sixth.status_code == 422
    assert sixth.json()["detail"] == (
        "Bina Maharjan already has 5 photos, the most a person can have. "
        "Remove one before adding another."
    )
    assert len(client.rt.db.list_photos("SUB-0001")) == 5


def test_without_consent_photos_are_refused(client):
    rt = client.rt
    add_person(rt, client.tmp, "SUB-0002", consent=False)
    path = photo(client.tmp / "uploads" / "x.jpg", RED2)
    with path.open("rb") as f:
        refused = client.post(
            "/api/subjects/SUB-0002/photos", files={"photo": ("x.jpg", f, "image/jpeg")}
        )
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Record consent for Bina Maharjan before adding photos of them."
    )
    assert len(rt.db.list_photos("SUB-0002")) == 1
    with pytest.raises(runtime_module.ConsentRequiredError):  # the runtime refuses too
        rt.add_photo("SUB-0002", path, "asha", confirmed=True)


@pytest.mark.parametrize(
    ("faces", "message"),
    [
        (0, "No face was found in this photo. Use a clear photo of their face."),
        (2, "This photo has 2 faces. Use a photo with only Bina Maharjan in it."),
    ],
)
def test_a_photo_needs_exactly_one_face(client, faces, message):
    before = state(client)
    refused = upload(client, faces=faces)
    assert refused.status_code == 422 and refused.json()["detail"] == message
    assert state(client) == before


def test_a_face_that_may_be_someone_else_needs_confirmation(client):
    before = state(client)
    check = upload(client, colour=BLUE)
    assert check.status_code == 428
    assert check.json()["detail"] == (
        "This face may be someone else: it isn’t a match for the saved photos of "
        "Bina Maharjan. Add it only if you’re sure it’s them."
    )
    assert state(client) == before  # nothing saved without the confirmation

    confirmed = upload(client, colour=BLUE, confirm=True)
    assert confirmed.status_code == 200 and confirmed.json()["photos"] == 2
    entry = client.get("/api/audit").json()[0]
    assert entry["outcome"].endswith("· added although it may be someone else")


def test_watching_continues_with_the_old_face_data_during_the_change(client, monkeypatch):
    rt = client.rt
    old = state(client)["watching"]
    seen: list[bytes] = []

    def build_and_look(engine, images, k, template_id, model):
        i = rt.watchlist.armed_ids.index("SUB-0001")
        seen.append(rt.watchlist._matrix[i].tobytes())
        return fake_build_template(engine, images, k, template_id, model)

    monkeypatch.setattr(runtime_module, "build_template", build_and_look)
    assert upload(client).status_code == 200
    assert seen and all(s == old for s in seen)


def test_adding_fails_when_the_face_data_cannot_be_built(client, monkeypatch):
    before = state(client)

    def broken(engine, images, k, template_id, model):
        if len(images) > 1:
            raise NoFaceError("No face found in reference photo 1")
        return fake_build_template(engine, images, k, template_id, model)

    monkeypatch.setattr(runtime_module, "build_template", broken)
    assert upload(client).status_code == 422
    assert state(client) == before


def test_adding_fails_when_the_photo_cannot_be_copied(client, monkeypatch):
    before = state(client)

    def no_room(src, dst, *args, **kwargs):
        Path(dst).write_bytes(b"half")  # a half-written file
        raise OSError("No space left on device")

    monkeypatch.setattr(runtime_module.shutil, "copyfile", no_room)
    with pytest.raises(OSError):
        client.rt.add_photo("SUB-0001", photo(client.tmp / "u.jpg", RED2), "asha", False)
    assert state(client) == before  # and no half-written file left behind


def test_adding_fails_when_saving_fails_half_way(client, monkeypatch):
    rt = client.rt
    before = state(client)

    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(rt.db, "_replace_template", fail)  # after the photo row is written
    with pytest.raises(sqlite3.OperationalError):
        rt.add_photo("SUB-0001", photo(client.tmp / "u.jpg", RED2), "asha", False)
    assert state(client) == before
    assert "Add photo" not in actions(client)


def test_removing_a_photo_deletes_it_and_rebuilds_the_face_data(client):
    upload(client, name="a.jpg")
    upload(client, colour=PINK, name="b.jpg")
    photos = client.rt.db.list_photos("SUB-0001")
    gone = photos[1]

    removed = client.delete(f"/api/subjects/SUB-0001/photos/{gone.id}")
    assert removed.status_code == 200, removed.text
    assert [p["id"] for p in removed.json()["photo_list"]] == [photos[0].id, photos[2].id]
    assert not Path(gone.path).exists()
    assert state(client)["templates"][0][1] == 2
    assert actions(client)[0] == "Remove photo"


def test_removing_the_main_photo_makes_the_oldest_other_one_main(client):
    upload(client, name="a.jpg")
    upload(client, colour=PINK, name="b.jpg")
    main, second, third = client.rt.db.list_photos("SUB-0001")
    body = client.delete(f"/api/subjects/SUB-0001/photos/{main.id}").json()
    assert body["main_photo"] == second.id
    assert [(p["id"], p["main"]) for p in body["photo_list"]] == [
        (second.id, True),
        (third.id, False),
    ]


def test_the_last_photo_stays(client):
    only = client.rt.db.list_photos("SUB-0001")[0]
    refused = client.delete(f"/api/subjects/SUB-0001/photos/{only.id}")
    assert refused.status_code == 422
    assert refused.json()["detail"] == (
        "A person needs at least one photo, so the last one can’t be removed. To stop "
        "looking for Bina Maharjan, remove them instead."
    )
    assert Path(only.path).exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root can delete from a locked folder")
def test_a_photo_that_cannot_be_deleted_changes_nothing(client):
    upload(client)
    before = state(client)
    photo_id = before["photos"][1][0]
    folder = client.rt.data_dir / "subjects" / "SUB-0001"
    folder.chmod(0o500)
    try:
        refused = client.delete(f"/api/subjects/SUB-0001/photos/{photo_id}")
    finally:
        folder.chmod(0o700)
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith(
        "Couldn’t delete this photo of Bina Maharjan, so it was kept and nothing changed."
    )
    assert state(client) == before
    log = client.get("/api/audit").json()
    assert log[0]["action"] == "Remove photo failed" and "Remove photo" not in actions(client)
    # It can be tried again once the folder can be changed.
    assert client.delete(f"/api/subjects/SUB-0001/photos/{photo_id}").status_code == 200


def test_removing_fails_when_the_face_data_cannot_be_built(client, monkeypatch):
    upload(client)
    before = state(client)
    photo_id = before["photos"][1][0]

    def broken(*args, **kwargs):
        raise NoFaceError("No face found in reference photo 1")

    monkeypatch.setattr(runtime_module, "build_template", broken)
    refused = client.delete(f"/api/subjects/SUB-0001/photos/{photo_id}")
    assert refused.status_code == 422 and refused.json()["detail"].startswith("Nothing was changed")
    assert state(client) == before


def test_removing_fails_when_saving_fails_half_way_and_the_file_is_kept(client, monkeypatch):
    upload(client)
    rt = client.rt
    before = state(client)
    photo_id = before["photos"][1][0]

    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(rt.db, "_replace_template", fail)
    with pytest.raises(sqlite3.OperationalError):
        rt.remove_photo("SUB-0001", photo_id, "asha")
    assert state(client) == before  # the file is deleted only as the very last step


def test_choosing_the_main_photo(client):
    upload(client, colour=PINK)
    first, second = client.rt.db.list_photos("SUB-0001")
    body = client.post(f"/api/subjects/SUB-0001/photos/{second.id}/main").json()
    assert body["main_photo"] == second.id
    assert client.get("/api/subjects/SUB-0001/photo").content == Path(second.path).read_bytes()
    assert actions(client)[0] == "Main photo"
    assert client.post("/api/subjects/SUB-0001/photos/9999/main").status_code == 404


def test_photo_ids_are_never_given_out_again(client):
    upload(client, name="a.jpg")
    newest = client.rt.db.list_photos("SUB-0001")[-1].id
    client.delete(f"/api/subjects/SUB-0001/photos/{newest}")
    upload(client, name="b.jpg")
    assert client.rt.db.list_photos("SUB-0001")[-1].id > newest


def test_removing_a_person_deletes_all_their_photos(client):
    upload(client, name="a.jpg")
    upload(client, colour=PINK, name="b.jpg")
    paths = [Path(p.path) for p in client.rt.db.list_photos("SUB-0001")]
    assert len(paths) == 3 and all(p.exists() for p in paths)
    assert client.delete("/api/subjects/SUB-0001").status_code == 204
    assert not any(p.exists() for p in paths)
    assert client.rt.db._conn.execute("SELECT COUNT(*) FROM subject_photos").fetchone()[0] == 0


def test_unknown_photos_are_not_found(client):
    assert client.get("/api/subjects/SUB-0001/photos/9999").status_code == 404
    assert client.delete("/api/subjects/SUB-0001/photos/9999").status_code == 404


def test_photos_saved_before_are_kept_by_the_upgrade(tmp_path):
    path = tmp_path / "spyder.db"
    old = Database(path, upgrades=UPGRADES[:4])  # version 6, one photo list per person
    with old._conn:
        old._conn.execute(
            "INSERT INTO subjects (id, name, created_at, created_by, quality, photos,"
            " consent_by) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "SUB-0001",
                "Bina Maharjan",
                "2026-10-01T09:00:00",
                "op.anna",
                0.7,
                json.dumps([str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")]),
                "op.anna",
            ),  # fmt: skip
        )
    old.close()
    db = Database(path)
    photos = db.list_photos("SUB-0001")
    assert [(Path(p.path).name, p.main) for p in photos] == [("a.jpg", True), ("b.jpg", False)]
    assert all(p.added_by == "op.anna" for p in photos)
    assert db.get_subject("SUB-0001").photos == [str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")]
    db.close()


def test_new_folder_files_are_unique(client):
    upload(client, name="same.jpg")
    upload(client, name="same.jpg")
    files = [Path(p.path).name for p in client.rt.db.list_photos("SUB-0001")]
    assert len(set(files)) == 3
    shutil.rmtree(client.tmp / "uploads")
