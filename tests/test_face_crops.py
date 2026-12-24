"""Saved photos cropped around their face: only when exactly one face is found, in memory
only, and never a crop of a photo that has been changed or removed.

No face models are loaded. The stand-in detector finds each red square in a photo.
"""

from __future__ import annotations

import os
import struct
import threading
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from spyderweb.api.app import create_app
from spyderweb.api.face_crops import FaceCrops
from spyderweb.api.runtime import LockedEngine, QuickScan
from spyderweb.types import Template
from test_api import LocalClient, another, settings_in, signed_in
from test_camera_signal import wait_until

FACE = "/api/subjects/SUB-0001/face.jpg"
GREEN, BLUE = (60, 160, 60), (170, 90, 40)  # BGR; the background tells photos apart
WIDTH, HEIGHT = 400, 600
BOX = (200, 60, 260, 140)  # the face in a drawn photo, away from the middle


def draw(path: Path, faces: int = 1, background=GREEN) -> Path:
    image = np.full((HEIGHT, WIDTH, 3), background, np.uint8)
    for i in range(faces):
        x1, y1, x2, y2 = BOX
        image[y1 + i * 200 : y2 + i * 200, x1:x2] = (0, 0, 255)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


class Squares:
    """Finds each red square. A test can count, delay or break it."""

    def __init__(self):
        self.calls = 0
        self.together = self.most_together = 0
        self.error: Exception | None = None
        self.started = threading.Event()
        self.go_on = threading.Event()
        self.go_on.set()

    def detect(self, image):
        self.calls += 1
        self.together += 1
        self.most_together = max(self.most_together, self.together)
        try:
            self.started.set()
            assert self.go_on.wait(10)
            if self.error:
                raise self.error
            red = (image[..., 2] > 180) & (image[..., 1] < 90) & (image[..., 0] < 90)
            _, _, stats, _ = cv2.connectedComponentsWithStats(red.astype(np.uint8))
            return [
                SimpleNamespace(bbox=(int(x), int(y), int(x + w), int(y + h)))
                for x, y, w, h, area in stats[1:]
                if area > 500
            ]
        finally:
            self.together -= 1


class Engine:
    model_name, dim, recognizer = "arcface_r50", 512, None

    def __init__(self):
        self.detector = Squares()


@pytest.fixture
def page(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        rt = c.app.state.runtime
        rt._engine = LockedEngine(Engine())
        c.rt, c.detector = rt, rt._engine.detector
        c.photo = draw(rt.data_dir / "subjects" / "SUB-0001" / "ref_1.jpg")
        rt.db.add_subject("SUB-0001", "Bina Maharjan", "asha", 0.7, [c.photo], consent_by="asha")
        yield signed_in(c, "asha")


def template(subject_id="SUB-0001") -> Template:
    return Template(subject_id, "arcface_r50", 1, 1, np.ones(512, np.float32) / 512**0.5)


def add_second_photo(page, background=BLUE) -> int:
    path = draw(page.photo.with_name("second.jpg"), background=background)
    return page.rt.db.add_photo("SUB-0001", path, "asha", template(), 0.7, "Photo {id}").id


def picture(response) -> np.ndarray:
    assert response.status_code == 200, response.text
    return cv2.imdecode(np.frombuffer(response.content, np.uint8), cv2.IMREAD_COLOR)


def background(response) -> str:
    b, g, _ = picture(response)[3, 3]
    return "green" if g > b else "blue"


def in_background(call):
    """Run `call` in a thread; .result() waits for what it returned."""
    done = {}

    def run():
        done["value"] = call()

    thread = threading.Thread(target=run)
    thread.start()

    def result():
        thread.join(10)
        assert not thread.is_alive()
        return done["value"]

    return SimpleNamespace(result=result)


def test_one_face_is_cropped_with_the_same_margin_as_the_cameras(page):
    response = page.get(FACE)
    assert response.headers["content-type"] == "image/jpeg"
    assert response.headers["cache-control"] == "no-store"  # the browser keeps no copy either
    h, w = picture(response).shape[:2]
    # The face is 60 x 80; 40% more on every side.
    assert abs(w - 108) <= 3 and abs(h - 144) <= 3
    red = picture(response)[h // 2, w // 2]
    assert red[2] > 180 and red[0] < 90


def test_signed_out_gets_nothing_and_staff_may_see_it(page):
    page.rt.quick_scans["QS-1"] = QuickScan("QS-1", template("QS-1"), page.photo, 0.7, "", "asha")
    signed_out = LocalClient(page.app)
    assert signed_out.get(FACE).status_code == 401
    assert signed_out.get("/api/quickscans/QS-1/face.jpg").status_code == 401
    assert page.detector.calls == 0
    assert another(page, "Ben", "staff").get(FACE).status_code == 200


@pytest.mark.parametrize("faces", [0, 2, 3])
def test_no_face_or_several_gives_no_crop(page, faces):
    draw(page.photo, faces)
    for _ in range(2):
        response = page.get(FACE)
        assert response.status_code == 404
        assert response.headers["cache-control"] == "no-store"
    assert page.detector.calls == 1  # remembered too
    assert page.get("/api/subjects/SUB-0001/photo").status_code == 200  # the whole photo


def test_a_face_at_the_edge_of_the_photo(page):
    image = np.full((300, 300, 3), GREEN, np.uint8)
    image[0:80, 0:60] = (0, 0, 255)
    cv2.imwrite(str(page.photo), image)
    h, w = picture(page.get(FACE)).shape[:2]
    assert abs(w - 84) <= 3 and abs(h - 112) <= 3  # no margin where the photo ends


@pytest.mark.parametrize("orientation, turn", [
    (6, cv2.ROTATE_90_COUNTERCLOCKWISE), (8, cv2.ROTATE_90_CLOCKWISE), (3, cv2.ROTATE_180),
])  # fmt: skip
def test_a_photo_saved_sideways_by_a_phone_is_cropped_upright(page, orientation, turn):
    upright = picture(page.get(FACE)).shape
    image = np.full((HEIGHT, WIDTH, 3), GREEN, np.uint8)
    x1, y1, x2, y2 = BOX
    image[y1:y2, x1:x2] = (0, 0, 255)
    data = cv2.imencode(".jpg", cv2.rotate(image, turn), [cv2.IMWRITE_JPEG_QUALITY, 95])[1]
    # The phone saves the picture as its sensor sees it, with a note of how to turn it.
    tiff = b"MM\x00*" + struct.pack(">IHHHIHHI", 8, 1, 0x0112, 3, 1, orientation, 0, 0)
    exif = b"Exif\x00\x00" + tiff
    data = data.tobytes()
    page.photo.write_bytes(
        data[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + data[2:]
    )
    page.rt.face_crops.forget("SUB-0001")
    sideways = picture(page.get(FACE)).shape
    assert sideways[0] > sideways[1]
    assert abs(sideways[0] - upright[0]) <= 3 and abs(sideways[1] - upright[1]) <= 3


def test_two_requests_at_once_do_the_work_once(page):
    page.detector.go_on.clear()
    first = in_background(lambda: page.get(FACE))
    assert page.detector.started.wait(10)
    second = in_background(lambda: another(page, "Ben").get(FACE))
    threading.Event().wait(0.2)  # the second is waiting for the first now
    page.detector.go_on.set()
    a, b = first.result(), second.result()
    assert a.status_code == b.status_code == 200 and a.content == b.content
    assert page.detector.calls == 1


def test_different_crops_are_made_one_at_a_time(page):
    for i in range(2, 6):
        photo = draw(page.rt.data_dir / "subjects" / f"SUB-000{i}" / "ref_1.jpg")
        page.rt.db.add_subject(f"SUB-000{i}", "Someone", "asha", 0.7, [photo], consent_by="asha")
    asked = [
        in_background(lambda i=i: page.get(f"/api/subjects/SUB-000{i}/face.jpg"))
        for i in range(1, 6)
    ]
    assert [a.result().status_code for a in asked] == [200] * 5
    assert page.detector.calls == 5 and page.detector.most_together == 1


def test_the_model_lock_is_free_while_a_crop_is_being_made(page):
    """Finding the face holds the lock the cameras use, never the one that loads models."""
    page.detector.go_on.clear()
    asked = in_background(lambda: page.get(FACE))
    assert page.detector.started.wait(10)
    assert page.rt._engine._lock.locked()
    assert not page.rt._engine_lock.locked()
    assert page.rt._photo_lock.acquire(blocking=False)
    page.rt._photo_lock.release()
    page.detector.go_on.set()
    assert asked.result().status_code == 200


def test_reading_and_cropping_are_outside_the_engine_lock(page, monkeypatch):
    import spyderweb.api.face_crops as module

    locked = []
    for name in ("load_image", "to_jpeg"):
        real = getattr(module, name)

        def spy(*args, real=real, **kwargs):
            locked.append(page.rt._engine._lock.locked())
            return real(*args, **kwargs)

        monkeypatch.setattr(module, name, spy)
    assert page.get(FACE).status_code == 200
    assert locked == [False, False]


def test_a_new_main_photo_replaces_the_crop(page):
    assert background(page.get(FACE)) == "green"
    second = add_second_photo(page)
    assert page.post(f"/api/subjects/SUB-0001/photos/{second}/main").status_code == 200
    assert background(page.get(FACE)) == "blue"


def test_the_main_photo_changes_while_its_crop_is_being_made(page):
    second = add_second_photo(page)
    page.detector.go_on.clear()
    asked = in_background(lambda: page.get(FACE))
    assert page.detector.started.wait(10)
    assert page.post(f"/api/subjects/SUB-0001/photos/{second}/main").status_code == 200
    page.detector.go_on.set()
    assert background(asked.result()) == "blue"
    assert background(page.get(FACE)) == "blue"
    assert page.detector.calls == 2


@pytest.mark.parametrize("being_made", [False, True])
def test_a_removed_photo_is_never_shown_again(page, monkeypatch, being_made):
    import spyderweb.api.runtime as runtime_module

    monkeypatch.setattr(runtime_module, "build_template", lambda *a, **k: (template(), 0.7))
    add_second_photo(page)
    first = page.rt.db.list_photos("SUB-0001")[0].id
    if being_made:
        page.detector.go_on.clear()
        asked = in_background(lambda: page.get(FACE))
        assert page.detector.started.wait(10)
    else:
        assert background(page.get(FACE)) == "green"
    assert page.delete(f"/api/subjects/SUB-0001/photos/{first}").status_code == 200
    page.detector.go_on.set()
    if being_made:
        assert background(asked.result()) == "blue"
    assert background(page.get(FACE)) == "blue"


@pytest.mark.parametrize("being_made", [False, True])
def test_a_removed_person_has_no_crop(page, being_made):
    if being_made:
        page.detector.go_on.clear()
        asked = in_background(lambda: page.get(FACE))
        assert page.detector.started.wait(10)
    else:
        assert page.get(FACE).status_code == 200
    assert page.delete("/api/subjects/SUB-0001").status_code == 204
    page.detector.go_on.set()
    if being_made:
        assert asked.result().status_code == 404
    assert page.get(FACE).status_code == 404
    assert not page.rt.face_crops._crops and page.rt.face_crops._bytes == 0  # forgotten


@pytest.mark.parametrize("being_made", [False, True])
def test_a_quick_look_is_cropped_until_it_ends(page, being_made):
    photo = draw(page.rt.data_dir / "quickscans" / "QS-1.jpg")
    # On Linux a file's time can be about 1 ms behind time.time(), so set it clearly later:
    # the clean-up at startup deletes older ones.
    os.utime(photo, (page.rt.started_at + 60, page.rt.started_at + 60))
    page.rt.quick_scans["QS-1"] = QuickScan("QS-1", template("QS-1"), photo, 0.7, "", "asha")
    page.rt.watchlist.arm(template("QS-1"))
    url = "/api/quickscans/QS-1/face.jpg"
    if being_made:
        page.detector.go_on.clear()
        asked = in_background(lambda: page.get(url))
        assert page.detector.started.wait(10)
    else:
        assert picture(page.get(url)).shape[0] > 100
    assert page.delete("/api/quickscans/QS-1").status_code == 204
    page.detector.go_on.set()
    if being_made:
        assert asked.result().status_code == 404
    assert page.get(url).status_code == 404
    assert not page.rt.face_crops._crops


def test_a_failure_is_not_remembered(page):
    page.detector.error = RuntimeError("the model stopped")
    failed = page.get(FACE)
    assert failed.status_code == 503 and "model stopped" not in failed.text
    page.detector.error = None
    assert page.get(FACE).status_code == 200


def test_the_one_waiting_tries_itself_when_the_first_fails(page):
    page.detector.error = RuntimeError("once")
    page.detector.go_on.clear()
    first = in_background(lambda: page.get(FACE))
    assert page.detector.started.wait(10)
    second = in_background(lambda: another(page, "Ben").get(FACE))
    # Only the first try fails: the error is cleared once it has been raised.
    real = page.detector.detect

    def detect(image):
        page.detector.error = None
        return real(image)

    page.rt._engine._engine.detector.detect = detect
    page.detector.go_on.set()
    assert first.result().status_code == 503
    assert second.result().status_code == 200


def test_a_missing_photo_file_is_not_found(page):
    assert page.get(FACE).status_code == 200
    page.photo.unlink()
    assert page.get(FACE).status_code == 404


def test_nothing_is_written_to_disk(page):
    before = sorted(p for p in page.rt.data_dir.rglob("*") if "spyder.db" not in p.name)
    assert page.get(FACE).status_code == 200
    assert sorted(p for p in page.rt.data_dir.rglob("*") if "spyder.db" not in p.name) == before


def test_only_a_limited_amount_is_kept(tmp_path):
    squares = Squares()
    crops = FaceCrops(squares.detect, keep_bytes=3 * 1024)
    photos = [draw(tmp_path / f"{i}.jpg", faces=0) for i in range(5)]
    for i, path in enumerate(photos):
        assert crops.get(f"P{i}", lambda i=i, path=path: (i, path)) is None
    assert [owner for owner, _ in crops._crops] == ["P2", "P3", "P4"]
    assert crops._bytes == 3 * 1024
    crops.get("P2", lambda: (2, photos[2]))  # used now, so P3 goes next
    crops.get("P0", lambda: (0, photos[0]))
    assert [owner for owner, _ in crops._crops] == ["P4", "P2", "P0"]


def test_the_crops_use_the_engines_own_lock(page):
    """The cameras and the crops never run the detector at the same moment."""
    engine = page.rt._engine
    with engine._lock:
        asked = in_background(lambda: page.get(FACE))
        assert not page.detector.started.wait(0.2)
    assert asked.result().status_code == 200
    wait_until(lambda: not engine._lock.locked())
