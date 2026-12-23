"""Thousands of sightings load quickly, and opening a sighting's report is logged."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from spyderweb.api.app import create_app
from spyderweb.watch.alerts import LiveAlert
from test_api import LocalClient, settings_in, signed_in

MANY = 5000


def sighting(alert_id: str, subject_id: str, camera: str, when: str) -> LiveAlert:
    return LiveAlert(alert_id, subject_id, camera, when, 0, 5, 0.5, 0.6, 3.0)


@pytest.fixture
def client(tmp_path):
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        signed_in(c, "asha")
        rt = c.app.state.runtime
        rt.db.add_subject("SUB-0001", "Bina Maharjan", "asha", 0.7, [], consent_by="asha")
        rt.db.add_subject("SUB-0002", "Kofi Mensah", "asha", 0.7, [], consent_by="asha")
        front = rt.db.add_camera("network", "Front door", "asha")
        back = rt.db.add_camera("network", "Back gate", "asha")
        rt.db.remove_camera(back.id)  # removed, but its sightings keep its name
        c.rt, c.front, c.back = rt, front.id, back.id
        yield c


def fill(c, count: int) -> None:
    rt = c.rt
    for k in range(count):
        alert_id = f"ALT-{k + 1:04d}"
        folder = rt.evidence_root / alert_id
        folder.mkdir(parents=True)
        (folder / "attributes.json").write_text(
            json.dumps([{"label": "Glasses", "confidence": 0.8}])
        )
        rt.db.upsert_alert(
            sighting(alert_id, ("SUB-0001", "SUB-0002")[k % 2], (c.front, c.back)[k % 3 == 0],
                     f"2026-{1 + k % 12:02d}-{1 + k % 28:02d}T10:{k % 60:02d}:00"),
            folder,
        )  # fmt: skip


def test_5000_sightings_load_quickly_without_reading_a_file_for_each(client, monkeypatch):
    fill(client, MANY)
    read: list[Path] = []
    original = Path.read_text

    def counting(self, *args, **kwargs):
        read.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", counting)
    started = time.perf_counter()
    response = client.get("/api/alerts")
    took = time.perf_counter() - started

    assert response.status_code == 200
    alerts = response.json()
    assert len(alerts) == MANY
    assert took < 1.5, f"took {took:.2f}s"
    assert read == []  # no file read per sighting
    assert all(a["attributes"] is None for a in alerts)
    assert [a["raised_at"] for a in alerts] == sorted(
        (a["raised_at"] for a in alerts), reverse=True
    )

    one = client.get("/api/alerts/ALT-0001").json()  # a single sighting has its appearance
    assert one["attributes"] == [{"label": "Glasses", "confidence": 0.8}]


def test_people_and_one_persons_sightings_stay_quick(client):
    fill(client, MANY)
    started = time.perf_counter()
    people = client.get("/api/subjects").json()
    person = client.get("/api/subjects/SUB-0001").json()
    assert time.perf_counter() - started < 1.5
    counts = {p["id"]: p["alert_count"] for p in people}
    assert counts == {"SUB-0001": MANY // 2, "SUB-0002": MANY // 2}
    assert len(person["history"]) == MANY // 2
    assert {a["subject_id"] for a in person["history"]} == {"SUB-0001"}


def test_lists_name_people_and_cameras_including_removed_ones(client):
    rt = client.rt
    rt.db.upsert_alert(
        sighting("ALT-0001", "SUB-0001", client.back, "2026-12-01T10:00:00"), Path("x")
    )
    rt.db.upsert_alert(
        sighting("ALT-0002", "SUB-0009", client.front, "2026-12-02T10:00:00"), Path("y")
    )
    rt.db.upsert_alert(sighting("ALT-0003", "SUB-0002", "CAM-77", "2026-12-03T10:00:00"), Path("z"))
    alerts = {a["id"]: a for a in client.get("/api/alerts").json()}
    assert alerts["ALT-0001"]["camera_name"] == "Back gate"  # removed camera keeps its name
    assert alerts["ALT-0001"]["subject_name"] == "Bina Maharjan"
    assert alerts["ALT-0002"]["camera_name"] == "Front door"
    assert alerts["ALT-0002"]["subject_name"] == "(unsaved photo)"  # a removed person: no name
    assert alerts["ALT-0003"]["camera_name"] == "CAM-77"  # unknown camera: its number


def test_opening_a_report_is_logged(client):
    client.rt.db.upsert_alert(
        sighting("ALT-0001", "SUB-0001", client.front, "2026-12-01T10:00:00"), Path("x")
    )
    opened = client.post("/api/alerts/ALT-0001/report")
    assert opened.status_code == 204
    entry = client.get("/api/audit").json()[0]
    assert (entry["operator"], entry["action"], entry["subject"], entry["outcome"]) == (
        "asha", "Report", "SUB-0001", "ALT-0001 report opened",
    )  # fmt: skip
    assert client.post("/api/alerts/ALT-9999/report").status_code == 404
