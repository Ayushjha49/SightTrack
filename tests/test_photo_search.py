"""Searching recorded videos with a photo.

The photo isn't a person: nobody is added to People, and live cameras never look for its
face. Only the session that gave it can see or use it. The photo and its face data are
deleted when the person picks someone else, leaves, signs out, after an hour, and when the
server starts. The log says a photo was used, never which photo or whose face."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import spyderweb.api.runtime as runtime_module
from spyderweb.api.app import create_app
from spyderweb.api.events import EventBus
from spyderweb.api.photo_searches import FOLDER, KEEP_S
from spyderweb.api.runtime import Runtime
from spyderweb.backup.backups import FOLDERS
from spyderweb.perception.engine import AlignedFace, DetectedFace
from spyderweb.types import Frame
from test_api import LocalClient, another, settings_in, signed_in
from test_camera_signal import wait_until

DIM = 512
FACE = np.zeros(DIM, np.float32)
FACE[7] = 1.0  # every face the fake engine sees looks like this
# Five face points (eyes, nose, mouth corners) where a 112-pixel face would have them.
POINTS = np.array(
    [[38.3, 51.7], [73.5, 51.5], [56.0, 71.7], [41.5, 92.4], [70.7, 92.2]], np.float32
)


class FakeDetector:
    faces_in_photo = 1  # set by a test

    def detect(self, image):
        faces = []
        for i in range(self.faces_in_photo):
            offset = np.array([i * 120.0, 0.0], np.float32)
            faces.append(
                AlignedFace(
                    bbox=(int(20 + i * 120), 20, int(130 + i * 120 - i * 10), 140),
                    landmarks=POINTS + offset,
                    det_score=0.9, interocular_px=35.0, quality=0.9,
                    crop=np.zeros((112, 112, 3), np.uint8),
                )
            )  # fmt: skip
        return faces


class FakeEngine:
    """Finds faces without models. Every face it embeds is FACE."""

    detector = FakeDetector()
    model_name = "arcface_r50"
    dim = DIM
    recognizer = None

    def __init__(self, *args, **kwargs):
        pass

    def analyze(self, image, quality_gate=None):
        return [DetectedFace((20, 20, 130, 140), POINTS, 0.9, 35.0, 0.9, FACE.copy())]

    def embed_crop(self, crop):
        return FACE.copy()

    def largest_face(self, image):
        return self.analyze(image)[0]


class EndlessCamera:
    """A network camera made of plain pictures. Never a device."""

    def __init__(self, source_id):
        self.source_id = source_id
        self.closed = False

    def frames(self):
        i = 0
        while not self.closed:
            time.sleep(0.02)
            yield Frame(self.source_id, i, i * 0.2, np.full((240, 320, 3), 90, np.uint8))
            i += 1

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def no_models_no_camera(monkeypatch):
    monkeypatch.setattr(runtime_module, "FaceEngine", FakeEngine)
    monkeypatch.setattr(runtime_module, "list_cameras", lambda *a, **k: [])
    monkeypatch.setattr(
        runtime_module,
        "open_source",
        lambda spec, *a, source_id=None, **k: EndlessCamera(source_id),
    )
    FakeDetector.faces_in_photo = 1


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        c.rt = c.app.state.runtime
        yield signed_in(c, "sam", "staff")  # staff may search with a photo too


def photo_bytes() -> bytes:
    ok, data = cv2.imencode(".jpg", np.full((200, 300, 3), 120, np.uint8))
    assert ok
    return data.tobytes()


def give_photo(client, faces: int = 1, who=None):
    FakeDetector.faces_in_photo = faces
    return (who or client).post(
        "/api/photo-searches", files={"photo": ("holiday.jpg", photo_bytes(), "image/jpeg")}
    )


def search_files(rt: Runtime) -> list[Path]:
    folder = rt.data_dir / FOLDER
    return sorted(folder.iterdir()) if folder.exists() else []


def add_video(rt: Runtime, tmp_path: Path, name="Lobby") -> str:
    video = tmp_path / f"{name}.mp4"
    video.write_bytes(b"not really a video")
    return rt.db.add_recording(video, name, "", 10.0).id


@pytest.fixture
def quick_search(monkeypatch):
    """Searching a video takes no models: nothing is ever found."""
    monkeypatch.setattr(
        runtime_module, "load_or_index", lambda *a, **k: ([], SimpleNamespace(faces_rejected=0))
    )
    result = SimpleNamespace(
        threshold=0.36, target_fpir=0.01, faces_searched=0, best_score=0.0, candidates=[], limit=20
    )
    monkeypatch.setattr(runtime_module, "search_tracks", lambda *a, **k: result)
    monkeypatch.setattr(runtime_module, "outcome_summary", lambda r: "no likely match")
    monkeypatch.setattr(runtime_module, "video_info", lambda p: SimpleNamespace(duration_s=10.0))


def search(client, search_id: str, videos: list[str], who=None):
    return (who or client).post(
        "/api/scans", json={"template_id": search_id, "recording_ids": videos}
    )


def finished(client, scan_id: str, who=None) -> dict:
    wait_until(
        lambda: (who or client).get(f"/api/scans/{scan_id}").json()["status"] in ("done", "failed")
    )
    return (who or client).get(f"/api/scans/{scan_id}").json()


# Giving a photo ------------------------------------------------------------------------


def test_a_photo_with_no_face_is_refused_and_not_kept(client):
    reply = give_photo(client, faces=0)
    assert reply.status_code == 422
    assert reply.json()["detail"].startswith("No face found in this photo.")
    assert search_files(client.rt) == []
    assert client.rt.photo_searches.ids() == set()


def test_a_photo_with_one_face_is_ready_to_search(client):
    reply = give_photo(client)
    assert reply.status_code == 201
    body = reply.json()
    assert body["id"].startswith("PS-") and len(body["faces"]) == 1 and body["face"] == 0
    assert [p.name for p in search_files(client.rt)] == [f"{body['id']}.jpg"]
    assert client.get(f"/api/photo-searches/{body['id']}/photo").status_code == 200
    assert client.rt.db.list_subjects() == []  # nobody is added to People
    assert len(client.rt.watchlist) == 0


def test_with_several_faces_the_person_picks_one(client, tmp_path, quick_search):
    body = give_photo(client, faces=3).json()
    assert len(body["faces"]) == 3 and body["face"] is None
    video = add_video(client.rt, tmp_path)
    assert search(client, body["id"], [video]).status_code == 404  # no face chosen yet
    assert (
        client.post(f"/api/photo-searches/{body['id']}/face", json={"face": 3}).status_code == 422
    )
    chosen = client.post(f"/api/photo-searches/{body['id']}/face", json={"face": 2})
    assert chosen.status_code == 200 and chosen.json()["face"] == 2
    scan = search(client, body["id"], [video])
    assert scan.status_code == 202
    assert finished(client, scan.json()["id"])["status"] == "done"


def test_the_log_says_a_photo_was_used_without_the_photo_or_a_name(client, tmp_path, quick_search):
    body = give_photo(client).json()
    scan = search(client, body["id"], [add_video(client.rt, tmp_path)]).json()
    finished(client, scan["id"])
    entry = client.rt.db.audit_log()[0]
    assert (entry.operator, entry.action, entry.subject) == ("sam", "Search with a photo", "—")
    assert entry.outcome == "Lobby · no likely match"  # the name shown, not the file name
    for e in client.rt.db.audit_log():
        assert body["id"] not in f"{e.subject} {e.outcome}" and "holiday" not in e.outcome


def test_search_photos_are_never_in_backups():
    assert FOLDER not in FOLDERS


# Deleted in every case -------------------------------------------------------------------


def test_picking_someone_else_deletes_the_photo(client):
    body = give_photo(client).json()
    reply = client.delete(f"/api/photo-searches/{body['id']}")
    assert reply.status_code == 200 and reply.json() == {"deleted": True}
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()
    assert client.get(f"/api/photo-searches/{body['id']}/photo").status_code == 404


def test_a_new_photo_replaces_the_last_one(client):
    first = give_photo(client).json()
    second = give_photo(client).json()
    assert [p.stem for p in search_files(client.rt)] == [second["id"]]
    assert client.rt.photo_searches.ids() == {second["id"]}
    assert client.get(f"/api/photo-searches/{first['id']}/photo").status_code == 404


def test_signing_out_deletes_the_photo_and_its_results(client, tmp_path, quick_search):
    body = give_photo(client).json()
    scan = search(client, body["id"], [add_video(client.rt, tmp_path)]).json()
    finished(client, scan["id"])
    assert client.post("/api/signout").status_code == 204
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()
    assert scan["id"] not in client.rt.scans


def test_after_an_hour_the_photo_is_deleted(client):
    clock = [time.time()]
    client.rt.photo_searches.clock = lambda: clock[0]
    body = give_photo(client).json()
    clock[0] += KEEP_S - 1
    client.rt.expire_photo_searches()
    assert len(search_files(client.rt)) == 1
    assert client.get(f"/api/photo-searches/{body['id']}/photo").status_code == 200
    clock[0] += 1  # exactly an hour
    assert client.get(f"/api/photo-searches/{body['id']}/photo").status_code == 404
    client.rt.expire_photo_searches()
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()


def test_the_hourly_check_deletes_without_anyone_asking(client):
    clock = [time.time()]
    client.rt.photo_searches.clock = lambda: clock[0]
    give_photo(client)
    clock[0] += KEEP_S
    client.rt.expire_photo_searches()
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()


def test_server_start_deletes_search_photos_left_from_before(tmp_path):
    settings = settings_in(tmp_path)
    folder = settings.paths.resolve(settings.paths.data_dir) / FOLDER
    folder.mkdir(parents=True)
    (folder / "PS-0123456789ABCDEF.jpg").write_bytes(photo_bytes())
    rt = Runtime(settings)
    try:
        assert not folder.exists() or list(folder.iterdir()) == []
    finally:
        rt.shutdown()
        rt.db.close()


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can delete anything")
def test_a_photo_that_cant_be_deleted_is_tried_again(client):
    body = give_photo(client).json()
    folder = client.rt.data_dir / FOLDER
    folder.chmod(0o500)
    try:
        assert client.delete(f"/api/photo-searches/{body['id']}").json() == {"deleted": False}
        assert client.rt.photo_searches.ids() == set()  # the face data is gone already
    finally:
        folder.chmod(0o700)
    client.rt.expire_photo_searches()
    assert search_files(client.rt) == []


# Only for the session that gave it ---------------------------------------------------------


def test_nobody_else_can_see_or_use_a_search(client, tmp_path, quick_search):
    body = give_photo(client).json()
    video = add_video(client.rt, tmp_path)
    scan = search(client, body["id"], [video]).json()
    finished(client, scan["id"])
    asha = another(client, "asha", "owner")  # even an owner
    assert asha.get(f"/api/photo-searches/{body['id']}/photo").status_code == 404
    assert asha.post(f"/api/photo-searches/{body['id']}/face", json={"face": 0}).status_code == 404
    assert search(asha, body["id"], [video]).status_code == 404
    assert asha.get(f"/api/scans/{scan['id']}").status_code == 404
    assert asha.get(f"/api/scans/{scan['id']}/candidates/1/face.jpg").status_code == 404
    asha.delete(f"/api/photo-searches/{body['id']}")
    assert client.get(f"/api/photo-searches/{body['id']}/photo").status_code == 200  # still there
    # The same person signed in on another browser is another session too.
    sam_elsewhere = another(client, "sam", "staff")
    assert sam_elsewhere.get(f"/api/photo-searches/{body['id']}/photo").status_code == 404


def test_search_progress_goes_only_to_its_own_session():
    bus = EventBus()
    loop = asyncio.new_event_loop()
    try:
        bus.bind(loop)
        mine, theirs, anyone = bus.subscribe("mine"), bus.subscribe("theirs"), bus.subscribe(None)
        bus.publish("scan", only_session="mine", id="x")
        bus.publish("feed", message="for everyone")
        loop.run_until_complete(asyncio.sleep(0))
        got = {name: [q.get_nowait()["type"] for _ in range(q.qsize())]
               for name, q in (("mine", mine), ("theirs", theirs), ("anyone", anyone))}  # fmt: skip
        assert got == {"mine": ["scan", "feed"], "theirs": ["feed"], "anyone": ["feed"]}
    finally:
        loop.close()


# Live cameras never look for it ---------------------------------------------------------------


def test_live_cameras_never_look_for_a_search_face(client, tmp_path, quick_search):
    rt = client.rt
    owner = another(client, "asha", "owner")
    assert (
        owner.post(
            "/api/sources",
            json={"kind": "network", "target": "rtsp://10.0.0.5/gate", "name": "Gate"},
        ).status_code
        == 201
    )
    wait_until(lambda: any(s.status == "online" for s in rt.sources.values()))

    body = give_photo(client).json()  # the camera sees exactly this face all the time
    scan = search(client, body["id"], [add_video(rt, tmp_path)]).json()
    finished(client, scan["id"])
    assert owner.put("/api/settings", json={"quality_gate": 0.5}).status_code == 200  # re-arms
    rt.rearm()
    time.sleep(0.5)
    assert body["id"] not in rt.watchlist.armed_ids
    assert len(rt.watchlist) == 0
    assert rt.db.list_alerts() == []

    # The camera would make a sighting for a face it was asked to look for.
    quick = rt.quick_scan(_photo_file(tmp_path), "asha")
    wait_until(lambda: any(a.subject_id == quick.id for a in rt.db.list_alerts()), timeout=10)
    assert all(a.subject_id == quick.id for a in rt.db.list_alerts())


def _photo_file(tmp_path: Path) -> Path:
    path = tmp_path / "quick.jpg"
    path.write_bytes(photo_bytes())
    return path


# Leaving, closing the tab or signing out while the photo is still uploading ------------------


def give_with_key(client, key: str, faces: int = 1, who=None):
    FakeDetector.faces_in_photo = faces
    return (who or client).post(
        "/api/photo-searches",
        files={"photo": ("holiday.jpg", photo_bytes(), "image/jpeg")},
        data={"upload_key": key},
    )


def test_a_page_that_left_before_its_upload_arrived_keeps_nothing(client):
    # The page cancels its key as it goes (left Search, or closed the tab); the upload
    # arrives afterwards.
    assert client.delete("/api/photo-searches/uploads/page-key-0001").json() == {"deleted": True}
    reply = give_with_key(client, "page-key-0001")
    assert reply.status_code == 409
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()


def test_a_page_that_left_while_its_upload_was_being_read_keeps_nothing(client, monkeypatch):
    # The cancel arrives while the server is still finding the faces.
    real = FakeDetector.detect

    def slow(self, image):
        assert client.delete("/api/photo-searches/uploads/page-key-0002").status_code == 200
        return real(self, image)

    monkeypatch.setattr(FakeDetector, "detect", slow)
    assert give_with_key(client, "page-key-0002").status_code == 409
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()


def test_cancelling_after_the_upload_finished_deletes_it(client):
    body = give_with_key(client, "page-key-0003").json()
    assert client.rt.photo_searches.ids() == {body["id"]}
    reply = client.delete("/api/photo-searches/uploads/page-key-0003")
    assert reply.json() == {"deleted": True}
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()


def test_only_its_own_session_can_cancel_an_upload(client):
    body = give_with_key(client, "page-key-0004").json()
    asha = another(client, "asha", "owner")
    asha.delete("/api/photo-searches/uploads/page-key-0004")
    assert client.rt.photo_searches.ids() == {body["id"]}
    assert give_with_key(client, "page-key-0005").status_code == 201  # asha's key isn't sam's


def test_an_upload_key_must_be_a_plain_key(client):
    assert give_with_key(client, "../../etc").status_code == 422
    assert client.delete("/api/photo-searches/uploads/x").status_code == 422
    assert search_files(client.rt) == []


def test_signing_out_during_the_upload_keeps_nothing(client, monkeypatch):
    # The session ends while the server is still finding the faces in the photo.
    real = FakeDetector.detect

    def sign_out_meanwhile(self, image):
        client.rt.db.end_all_sessions()
        return real(self, image)

    monkeypatch.setattr(FakeDetector, "detect", sign_out_meanwhile)
    reply = give_photo(client)
    assert reply.status_code == 401
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()


def test_a_session_ended_any_other_way_loses_its_search_within_a_minute(client):
    give_photo(client)
    client.rt.db.end_all_sessions()  # for example timed out, or the account was removed
    client.rt.expire_photo_searches()  # runs every minute
    assert search_files(client.rt) == [] and client.rt.photo_searches.ids() == set()


# Choosing another face -----------------------------------------------------------------


def test_choosing_another_face_drops_the_old_faces_search_and_result(
    client, tmp_path, quick_search
):
    body = give_photo(client, faces=2).json()
    video = add_video(client.rt, tmp_path)
    client.post(f"/api/photo-searches/{body['id']}/face", json={"face": 0})
    done = search(client, body["id"], [video]).json()
    finished(client, done["id"])
    client.post(f"/api/photo-searches/{body['id']}/face", json={"face": 1})
    assert client.get(f"/api/scans/{done['id']}").status_code == 404  # its result is gone
    # Choosing the same face again changes nothing.
    again = search(client, body["id"], [video]).json()
    finished(client, again["id"])
    client.post(f"/api/photo-searches/{body['id']}/face", json={"face": 1})
    assert client.get(f"/api/scans/{again['id']}").status_code == 200


def test_a_search_still_running_for_the_old_face_is_stopped(client, tmp_path, monkeypatch):
    import threading

    started, release = threading.Event(), threading.Event()

    def slow_index(*args, **kwargs):
        started.set()
        release.wait(10)
        return [], SimpleNamespace(faces_rejected=0)

    monkeypatch.setattr(runtime_module, "load_or_index", slow_index)
    monkeypatch.setattr(runtime_module, "video_info", lambda p: SimpleNamespace(duration_s=10.0))
    published: list[dict] = []
    real_publish = client.rt.bus.publish
    monkeypatch.setattr(
        client.rt.bus,
        "publish",
        lambda kind, **kw: (published.append({"type": kind, **kw}), real_publish(kind, **kw)),
    )
    body = give_photo(client, faces=2).json()
    client.post(f"/api/photo-searches/{body['id']}/face", json={"face": 0})
    running = search(client, body["id"], [add_video(client.rt, tmp_path)]).json()
    assert started.wait(5)
    client.post(f"/api/photo-searches/{body['id']}/face", json={"face": 1})
    published.clear()
    release.set()
    time.sleep(0.5)
    assert client.get(f"/api/scans/{running['id']}").status_code == 404
    assert [p for p in published if p["type"] == "scan"] == []  # nothing more is sent
    assert all(e.action != "Search with a photo" for e in client.rt.db.audit_log())


# Every face too unclear to compare ----------------------------------------------------------


def test_a_saved_video_index_remembers_its_unclear_faces(tmp_path, monkeypatch):
    from spyderweb.retrieval import indexing
    from spyderweb.retrieval.index import FaceIndex

    settings = settings_in(tmp_path)
    video = tmp_path / "Lobby.mp4"
    video.write_bytes(b"not really a video")
    calls = []

    def index_video(*args, **kwargs):
        calls.append(1)
        return FaceIndex(), indexing.IndexStats(20, 6, 6, 2, 0.1)

    monkeypatch.setattr(indexing, "index_video", index_video)
    first = indexing.load_or_index(FakeEngine(), video, settings)[1]
    again = indexing.load_or_index(FakeEngine(), video, settings)[1]
    assert calls == [1] and again.from_cache  # the second time it is read back
    assert first.faces_rejected == again.faces_rejected == 6


def test_a_search_where_every_face_was_unclear_says_so(client, tmp_path, monkeypatch):
    monkeypatch.setattr(
        runtime_module, "load_or_index", lambda *a, **k: ([], SimpleNamespace(faces_rejected=9))
    )
    result = SimpleNamespace(
        threshold=0.36, target_fpir=0.01, faces_searched=0, best_score=None, candidates=[], limit=20
    )
    monkeypatch.setattr(runtime_module, "search_tracks", lambda *a, **k: result)
    monkeypatch.setattr(runtime_module, "video_info", lambda p: SimpleNamespace(duration_s=10.0))
    body = give_photo(client).json()
    scan = finished(
        client, search(client, body["id"], [add_video(client.rt, tmp_path)]).json()["id"]
    )
    # The page says the faces were too unclear to compare, not that none was close enough.
    assert scan["faces_unclear"] == 9 and scan["result"]["faces_searched"] == 0


def test_the_best_score_and_its_picture_read_the_same(client, tmp_path, monkeypatch):
    # 0.51551 rounded once to 0.516 and once, after rounding to 0.5155, to 0.515. Both now
    # come from the same rounded value, and the pictures come in the order of their times.
    from spyderweb.types import SearchResult, TrackCandidate

    def match(rank, score, start, best):
        return TrackCandidate(
            "Lobby.mp4", rank, 0, best, score, 0.8, rank, (0, 0, 9, 9), start, best
        )

    found = [match(1, 0.51551, 0.0, 7.0), match(2, 0.45, 1.0, 6.0), match(3, 0.4, 2.0, 2.5)]
    result = SearchResult("s", "PS-x", "arcface_r50", 0.36, 0.01, 30, 0.51551, found)
    monkeypatch.setattr(
        runtime_module, "load_or_index", lambda *a, **k: ([], SimpleNamespace(faces_rejected=0))
    )
    monkeypatch.setattr(runtime_module, "search_tracks", lambda *a, **k: result)
    monkeypatch.setattr(runtime_module, "video_info", lambda p: SimpleNamespace(duration_s=10.0))
    body = give_photo(client).json()
    scan = finished(
        client, search(client, body["id"], [add_video(client.rt, tmp_path)]).json()["id"]
    )

    shown = scan["result"]
    by_rank = {c["rank"]: c for c in shown["candidates"]}
    [appearance] = shown["appearances"]
    assert shown["best_score"] == by_rank[appearance["best_rank"]]["score"] == appearance["score"]
    assert [by_rank[r]["time_s"] for r in appearance["ranks"]] == [2.5, 6.0, 7.0]
