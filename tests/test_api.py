"""API tests. The journey test drives the real models through HTTP, like the UI does."""

import time
from pathlib import Path

import cv2
import insightface
import numpy as np
import pytest
from fastapi.testclient import TestClient

from spyderweb.accounts import SESSION_COOKIE, hash_password, new_session_token, now, token_hash
from spyderweb.api.app import create_app
from spyderweb.config import PROJECT_ROOT, Settings, load_settings
from spyderweb.models import DETECTOR, RECOGNIZERS
from spyderweb.perception.engine import FaceDetector

MODELS_DIR = PROJECT_ROOT / "models"
SAMPLES = Path(insightface.__file__).parent / "data" / "images"
HAVE_MODELS = all(f.path(MODELS_DIR).exists() for f in (DETECTOR, RECOGNIZERS["arcface_r50"]))
OPERATOR = "op.test"
TEST_PASSWORD = "a test password, not a real one"
TEST_HASH = hash_password(TEST_PASSWORD)  # made once: scrypt is slow on purpose
LOCAL = "http://127.0.0.1:8000"


class LocalClient(TestClient):
    """A browser on this computer. The server answers only at this computer's own address,
    so tests use 127.0.0.1 instead of TestClient's made-up "testserver"."""

    def __init__(self, app, base_url: str = LOCAL, **kwargs) -> None:
        super().__init__(app, base_url=base_url, **kwargs)

    def websocket_connect(self, url: str, *args, **kwargs):
        # TestClient opens event connections at ws://testserver unless given a full address.
        if "://" not in url:
            url = self.base_url.copy_with(scheme="ws").join(url)
        return super().websocket_connect(str(url), *args, **kwargs)


def signed_in(client: LocalClient, name: str = OPERATOR, role: str = "owner") -> LocalClient:
    """`client`, signed in as `name` (an account made for the test if needed)."""
    db = client.app.state.runtime.db
    found = db.find_account(name)
    account = found[0] if found else db.add_account(name, TEST_HASH, role, "tests")
    token = new_session_token()
    db.start_session(account.id, token_hash(token), now())
    client.cookies.set(SESSION_COOKIE, token)
    return client


def another(client: LocalClient, name: str, role: str = "owner") -> LocalClient:
    """A second browser on the same server, signed in as someone else."""
    return signed_in(LocalClient(client.app), name, role)


def settings_in(tmp_path: Path) -> Settings:
    return Settings.model_validate(
        {
            "paths": {
                "data_dir": str(tmp_path / "data"),
                "database": str(tmp_path / "data" / "spyder.db"),
                "index_cache_dir": str(tmp_path / "cache"),
                "calibration_file": str(tmp_path / "calibration.json"),
                "models_dir": str(MODELS_DIR),
            }
        }
    )


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        yield signed_in(c)


def test_health_reports_status_and_model(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["model"] == "arcface_r50"


def test_settings_validation_and_missing_resources(client):
    assert client.put("/api/settings", json={"target_fpir": 2}).status_code == 422
    assert client.get("/api/subjects/SUB-9999").status_code == 404
    assert client.get("/api/alerts/ALT-9999").status_code == 404
    assert (
        client.post("/api/scans", json={"template_id": "SUB-1", "recording_ids": []}).status_code
        == 422
    )


def test_calibration_reports_provisional_threshold_without_data(client):
    body = client.get("/api/calibration").json()
    assert body["current"]["source"] == "provisional"
    assert body["calibrations"] == []


def wait_for(predicate, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.3)
    raise TimeoutError("condition not met in time")


def sample_media(tmp_path: Path) -> tuple[Path, Path]:
    """A cropped reference of the sample photo's largest face, and a clip of the whole group."""
    group = cv2.imread(str(SAMPLES / "t1.jpg"))

    face = max(FaceDetector(load_settings()).detect(group), key=lambda f: f.area)
    x1, y1, x2, y2 = face.bbox
    mx, my = (x2 - x1) // 2, (y2 - y1) // 2
    reference = tmp_path / "reference.jpg"
    cv2.imwrite(
        str(reference), cv2.resize(group[y1 - my : y2 + my, x1 - mx : x2 + mx], None, fx=2, fy=2)
    )
    small = cv2.resize(group, None, fx=0.5, fy=0.5)
    h, w = small.shape[:2]
    clip = tmp_path / "corridor.mp4"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), 25, (w, h))
    for i in range(50):
        writer.write(np.roll(small, i % 8, axis=1))
    writer.release()
    return reference, clip


def upload(client, route: str, field: str, path: Path, mime: str, **form) -> dict:
    with path.open("rb") as f:
        response = client.post(route, files={field: (path.name, f, mime)}, data=form)
    assert response.status_code in (200, 201), response.text
    return response.json()


def post(client, route: str, **body) -> dict:
    response = client.post(route, json=body)
    assert response.status_code in (200, 201, 202), response.text
    return response.json()


@pytest.mark.skipif(not HAVE_MODELS, reason="face models not downloaded")
def test_operator_journey_enrol_scan_live_alert_decide(client, tmp_path):
    reference, clip = sample_media(tmp_path)

    analysis = upload(client, "/api/faces/analyze", "photo", reference, "image/jpeg")
    assert len(analysis["faces"]) == 1 and 0 < analysis["faces"][0]["quality"] <= 1

    subject = upload(
        client, "/api/subjects", "photo", reference, "image/jpeg", name="Sample A", consent="true"
    )
    assert subject["id"] == "SUB-0001" and subject["armed"]
    photo = client.get("/api/subjects/SUB-0001/photo")
    assert photo.status_code == 200 and photo.headers["cache-control"] == "no-cache"

    recording = upload(client, "/api/recordings", "video", clip, "video/mp4", camera="CAM-01")
    scan = post(client, "/api/scans", template_id="SUB-0001", recording_ids=[recording["id"]])

    def finished():
        state = client.get(f"/api/scans/{scan['id']}").json()
        return state if state["status"] in ("done", "failed") else None

    done = wait_for(finished)
    assert done["status"] == "done", done["error"]
    candidates = done["result"]["candidates"]
    assert candidates and candidates[0]["score"] > done["result"]["threshold"]
    # A 2 s clip of one person: one appearance, holding every match, with the best picture.
    [appearance] = done["result"]["appearances"]
    assert done["result"]["limit"] == 20  # appearances shown at first; every match is sent
    assert sorted(appearance["ranks"]) == [c["rank"] for c in candidates]
    assert appearance["best_rank"] == 1 and appearance["score"] == candidates[0]["score"]
    assert 0 <= appearance["start_s"] <= appearance["end_s"] <= 2.1
    face = client.get(f"/api/scans/{scan['id']}/candidates/1/face.jpg")
    assert face.status_code == 200 and face.headers["content-type"] == "image/jpeg"

    # Replay the 2 s recording as a live source: one alert, then the replay ends by itself.
    source = post(client, "/api/sources", kind="replay", target=recording["id"])
    alert = wait_for(lambda: client.get("/api/alerts").json(), timeout=90)[0]
    assert alert["subject_id"] == "SUB-0001" and alert["status"] == "unverified"
    assert client.get(f"/api/alerts/{alert['id']}/face.jpg").status_code == 200
    wait_for(lambda: client.get(f"/api/sources/{source['id']}/snapshot.jpg").status_code == 200)
    wait_for(lambda: client.get("/api/sources").json()[0]["status"] == "ended", timeout=30)
    assert len(client.get("/api/alerts").json()) == 1

    # Stopping a replay mid-play keeps it on the wall, ready to play again.
    post(client, f"/api/sources/{source['id']}/reconnect")
    assert post(client, f"/api/sources/{source['id']}/stop")["status"] == "ended"
    assert [s["id"] for s in client.get("/api/sources").json()] == [source["id"]]
    assert client.get("/api/sources").json()[0]["status"] == "ended"

    decided = post(
        client, f"/api/alerts/{alert['id']}/decision",
        status="confirmed", note="seen", revision=alert["revision"],
    )  # fmt: skip
    assert decided["status"] == "confirmed"
    again = client.post(
        f"/api/alerts/{alert['id']}/decision",
        json={"status": "rejected", "revision": alert["revision"]},
    )
    assert again.status_code == 409
    client.delete(f"/api/sources/{source['id']}")

    # Deleting an uploaded recording removes the copy, its face index and its row.
    uploaded = list((tmp_path / "data" / "recordings").iterdir())
    assert len(uploaded) == 1 and any((tmp_path / "cache").iterdir())
    gone = client.delete(f"/api/recordings/{recording['id']}")
    assert gone.status_code == 204 and client.get("/api/recordings").json() == []
    assert not uploaded[0].exists() and not any((tmp_path / "cache").iterdir())

    actions = [e["action"] for e in client.get("/api/audit").json()]
    for expected in ("Add subject", "Search", "Alert", "Confirm", "Delete recording"):
        assert expected in actions


@pytest.mark.skipif(not HAVE_MODELS, reason="face models not downloaded")
def test_quick_scan_arm_save_and_discard(client, tmp_path):
    reference, _ = sample_media(tmp_path)
    quick = upload(client, "/api/quickscans", "photo", reference, "image/jpeg")
    assert quick["id"].startswith("QS-")
    assert client.get(f"/api/quickscans/{quick['id']}/photo").status_code == 200

    saved = client.post(
        f"/api/quickscans/{quick['id']}/save",
        data={"name": "Saved", "consent": "true"},
    )
    assert saved.status_code == 201 and saved.json()["armed"]
    assert client.get("/api/quickscans").json() == []  # saving disarms the unsaved quick scan

    second = upload(client, "/api/quickscans", "photo", reference, "image/jpeg")
    assert client.delete(f"/api/quickscans/{second['id']}").status_code == 204
