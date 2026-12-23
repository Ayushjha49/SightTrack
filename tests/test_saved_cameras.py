"""Cameras are remembered across restarts, without their addresses ever leaving one file.

No real camera is opened: sources and the live watch are replaced by fakes, and the list
of computer cameras is made up.
"""

from __future__ import annotations

import json
import logging
import os
import stat
import time
from pathlib import Path
from urllib.parse import quote

import pytest

import spyderweb.api.runtime as runtime_module
from spyderweb.api.app import create_app
from spyderweb.api.runtime import (
    ADDRESS_MISSING,
    STARTS_WHEN_TURNED_ON,
    STOPPED_BY_OPERATOR,
    Runtime,
)
from spyderweb.sources.addresses import FILE_NAME, AddressBook
from spyderweb.sources.devices import CameraDevice
from spyderweb.storage.db import UPGRADES, Database
from test_api import LocalClient, settings_in, signed_in
from test_camera_signal import FakeLive, FakeWatch, wait_until

SECRET = "Tr0ub4dor@&?pw=x"
ADDRESS = f"rtsp://admin:{quote(SECRET, safe='')}@10.0.0.5:554/Streaming/Channels/102"
ADDRESS_RAW = f"rtsp://admin:{SECRET}@10.0.0.6/live?user=admin&pwd={SECRET}"
FACETIME = CameraDevice(0, "FaceTime HD Camera")


class World:
    """Fakes shared by every runtime in a test, which survive its "restarts"."""

    def __init__(self, tmp_path: Path, monkeypatch):
        self.settings = settings_in(tmp_path)
        self.data = tmp_path / "data"
        self.opened: list[str] = []  # every spec a camera was opened with
        self.devices = [FACETIME]
        self.runtimes: list[Runtime] = []
        monkeypatch.setattr(runtime_module, "LiveWatch", FakeWatch)
        monkeypatch.setattr(runtime_module, "RECONNECT_S", 0.05)
        monkeypatch.setattr(runtime_module, "open_source", self.open)
        monkeypatch.setattr(runtime_module, "list_cameras", lambda: list(self.devices))

    def open(self, spec, *args, **kwargs):
        self.opened.append(spec)
        return FakeLive(100_000, gap_s=0.02)

    def runtime(self, rearm=None) -> Runtime:
        rt = Runtime(self.settings)
        rt._engine = object()  # never loaded: the fake watch does not use it
        rt.rearm = rearm or (lambda: None)
        self.runtimes.append(rt)
        return rt

    def restart(self, rt: Runtime, rearm=None) -> Runtime:
        rt.shutdown()
        rt.db.close()
        return self.runtime(rearm)

    def close(self) -> None:
        for rt in self.runtimes:
            rt.shutdown()
            rt.db.close()  # closing twice (after restart()) is harmless


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    yield w
    w.close()


def test_a_restart_brings_back_network_cameras_and_keeps_cameras_that_are_off_off(world):
    rt = world.runtime()
    gate = rt.add_source("network", ADDRESS, "Back gate", "asha")
    desk = rt.add_source("live", "0", "Desk", "asha", device_name=FACETIME.name)
    yard = rt.add_source("network", "rtsp://10.0.0.7/yard", "Yard", "asha")
    wait_until(lambda: all(s.status == "online" for s in (gate, desk, yard)))
    rt.orient_source(gate.id, mirror=True, rotate180=False)
    rt.rename_source(gate.id, "Back gate, left")
    rt.stop_source(yard.id)

    world.opened.clear()
    rt = world.restart(rt)
    states = rt.sources
    assert list(states) == [gate.id, desk.id, yard.id]
    # Before the models and people are loaded: "Connecting…", and no camera is opened.
    assert states[gate.id].status == "connecting"
    # This computer's camera doesn't start with SightTrack; the one an owner turned off stays
    # off. Neither is a fault.
    assert (states[desk.id].status, states[desk.id].error) == ("off", STARTS_WHEN_TURNED_ON)
    assert (states[yard.id].status, states[yard.id].error) == ("off", STOPPED_BY_OPERATOR)
    assert world.opened == []

    rt.warm_up()
    wait_until(lambda: states[gate.id].status == "online")
    time.sleep(0.2)
    assert world.opened == [ADDRESS]  # never the computer's camera, never the one turned off
    gate_now = rt.source_payload(states[gate.id])
    assert gate_now["name"] == "Back gate, left" and gate_now["mirror"] is True
    assert states[yard.id].status == "off" and states[desk.id].status == "off"

    # Turning the network camera on starts it, and it starts with SightTrack again.
    rt.reconnect_source(yard.id)
    wait_until(lambda: rt.sources[yard.id].status == "online")
    rt = world.restart(rt)
    assert rt.sources[yard.id].status == "connecting"


def test_cameras_wait_for_the_models_and_say_why_when_loading_fails(world):
    rt = world.runtime()
    rt.add_source("network", ADDRESS, "Back gate", "asha")
    world.opened.clear()

    def broken():
        raise RuntimeError("the face model file is missing")

    rt = world.restart(rt, rearm=broken)
    rt.warm_up()
    state = next(iter(rt.sources.values()))
    wait_until(lambda: state.status == "offline")
    assert "the face model file is missing" in state.error
    assert world.opened == []


def test_shutdown_reconnect_and_settings_changes_keep_the_saved_camera(world):
    rt = world.runtime()
    gate = rt.add_source("network", ADDRESS, "Back gate", "asha")
    book = AddressBook(world.data)
    rt.reconnect_source(gate.id)
    rt._restart_sources(keep_alerts=False)  # what a settings change does
    rt.shutdown()
    assert [c.id for c in rt.db.list_cameras()] == [gate.id]
    assert book.get(gate.id) == ADDRESS

    rt = world.restart(rt)
    rt.remove_source(gate.id, forget=True)  # only the user's removal forgets it
    assert rt.db.list_cameras() == []
    assert book.get(gate.id) is None
    rt = world.restart(rt)
    assert rt.sources == {}


def test_camera_ids_are_never_reused(world):
    rt = world.runtime()
    first = rt.add_source("network", "rtsp://10.0.0.1/a", "A", "asha")
    second = rt.add_source("network", "rtsp://10.0.0.2/b", "B", "asha")
    rt.remove_source(second.id, forget=True)
    third = rt.add_source("live", "0", "Desk", "asha", device_name=FACETIME.name)
    assert [first.id, second.id, third.id] == ["CAM-01", "CAM-02", "CAM-03"]  # a computer camera
    # A sighting from an older database names CAM-07: that number is taken too.
    insert_alert(rt.db, "ALT-0001", "CAM-07")
    assert rt.add_source("network", "rtsp://10.0.0.4/d", "D", "asha").id == "CAM-08"
    rt = world.restart(rt)
    assert rt.add_source("network", "rtsp://10.0.0.5/e", "E", "asha").id == "CAM-09"


def test_a_removed_camera_keeps_its_name_for_its_old_sightings(world):
    rt = world.runtime()
    gate = rt.add_source("network", ADDRESS, "Back gate", "asha")
    insert_alert(rt.db, "ALT-0001", gate.id)
    rt.remove_source(gate.id, forget=True)
    payload = rt.alert_payload(rt.db.get_alert("ALT-0001"))
    assert payload["camera_name"] == "Back gate"


def test_recorded_videos_do_not_come_back_but_keep_their_name(world, tmp_path):
    video = tmp_path / "corridor.mp4"
    video.write_bytes(b"")
    rt = world.runtime()
    replay = rt.add_source("replay", str(video), "Corridor", "asha")
    insert_alert(rt.db, "ALT-0001", replay.id)
    rt = world.restart(rt)
    assert rt.sources == {}
    assert rt.alert_payload(rt.db.get_alert("ALT-0001"))["camera_name"] == "Corridor"
    assert rt.add_source("network", "rtsp://10.0.0.1/a", "A", "asha").id == "CAM-02"


def test_another_device_at_the_cameras_number_is_not_switched_on(world):
    rt = world.runtime()
    desk = rt.add_source("live", "0", "Desk", "asha", device_name=FACETIME.name)
    world.devices = [CameraDevice(0, "OBS Virtual Camera")]
    world.opened.clear()
    rt = world.restart(rt)
    rt.warm_up()
    assert rt.sources[desk.id].status == "off"  # this computer's camera waits to be turned on
    rt.reconnect_source(desk.id)  # an owner's "Turn on"
    state = rt.sources[desk.id]
    wait_until(lambda: state.status == "offline")
    assert "OBS Virtual Camera" in state.error and "FaceTime HD Camera" in state.error
    assert world.opened == []

    world.devices = []  # unplugged: still not opened, and said so
    rt.reconnect_source(desk.id)
    assert "isn't connected" in rt.sources[desk.id].error
    assert world.opened == []


def test_a_missing_address_file_asks_to_add_the_camera_again(world):
    rt = world.runtime()
    gate = rt.add_source("network", ADDRESS, "Back gate", "asha")
    rt.shutdown()
    (world.data / FILE_NAME).unlink()
    world.opened.clear()
    rt = world.restart(rt)
    rt.warm_up()
    state = rt.sources[gate.id]
    wait_until(lambda: state.status == "offline")
    assert state.error == ADDRESS_MISSING and "Add this camera again" in state.error
    assert world.opened == []


def test_the_address_file_is_private_and_written_in_one_go(tmp_path):
    book = AddressBook(tmp_path)
    old_umask = os.umask(0)  # even with a permissive umask
    try:
        book.set("CAM-01", ADDRESS)
    finally:
        os.umask(old_umask)
    assert stat.S_IMODE((tmp_path / FILE_NAME).stat().st_mode) == 0o600
    book.set("CAM-02", ADDRESS_RAW)
    assert stat.S_IMODE((tmp_path / FILE_NAME).stat().st_mode) == 0o600
    assert [p.name for p in tmp_path.iterdir()] == [FILE_NAME]  # no temporary file left
    assert json.loads((tmp_path / FILE_NAME).read_text()) == {
        "CAM-01": ADDRESS,
        "CAM-02": ADDRESS_RAW,
    }
    book.forget("CAM-01")
    assert book.get("CAM-01") is None and book.get("CAM-02") == ADDRESS_RAW


def test_a_password_is_only_ever_in_the_address_file(world, monkeypatch, caplog, capsys):
    """Through the API: add, fail to connect, rename, stop, reconnect, restart, upgrade copy."""
    caplog.set_level(logging.DEBUG)
    failing = {"on": True}

    def open_or_fail(spec, *args, **kwargs):
        world.opened.append(spec)
        if failing["on"]:
            from spyderweb.sources.live import without_login

            raise ValueError(f"Could not open stream {without_login(spec)!r}.")
        return FakeLive(100_000, gap_s=0.02)

    monkeypatch.setattr(runtime_module, "open_source", open_or_fail)
    answers: list[str] = []

    def call(client, method, url, **kwargs):
        response = client.request(method, url, **kwargs)
        answers.append(response.text)
        return response

    with LocalClient(create_app(world.settings, warm_up=False)) as client:
        signed_in(client)
        rt = client.app.state.runtime
        rt._engine = object()  # never loaded: the fake watch does not use it
        for address in (ADDRESS, ADDRESS_RAW):
            response = call(
                client, "POST", "/api/sources", json={"kind": "network", "target": address}
            )
            assert response.status_code == 201
        first, second = list(rt.sources)
        wait_until(lambda: rt.sources[first].status == "offline")
        call(client, "GET", "/api/sources")
        call(client, "PATCH", f"/api/sources/{first}", json={"name": "Back gate"})
        call(client, "POST", f"/api/sources/{first}/stop")
        failing["on"] = False
        call(client, "POST", f"/api/sources/{first}/reconnect")
        wait_until(lambda: rt.sources[first].status == "online")
        call(client, "DELETE", f"/api/sources/{second}")
        call(client, "GET", "/api/sources")
        call(client, "GET", "/api/audit")
        assert [s["name"] for s in client.get("/api/sources").json()] == ["Back gate"]
    with LocalClient(create_app(world.settings, warm_up=False)) as client:
        signed_in(client)
        call(client, "GET", "/api/sources")

    # A safety copy, as an upgrade makes one.
    db = Database(world.settings.paths.resolve(world.settings.paths.database),
                  upgrades=[*UPGRADES, lambda conn: None])  # fmt: skip
    assert db.upgrade_copy is not None
    db.close()

    hidden = [SECRET, quote(SECRET, safe=""), "admin:"]
    output = capsys.readouterr()
    for text in [*answers, caplog.text, output.out, output.err]:
        assert not any(h in text for h in hidden), text
    holders = []
    for path in world.data.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            if any(h.encode() in content for h in hidden):
                holders.append(path.name)
    assert holders == [FILE_NAME]
    assert stat.S_IMODE((world.data / FILE_NAME).stat().st_mode) == 0o600
    saved = json.loads((world.data / FILE_NAME).read_text())
    assert list(saved.values()) == [ADDRESS]  # the removed camera's address is gone


def test_renaming_a_camera_needs_a_name(world):
    with LocalClient(create_app(world.settings, warm_up=False)) as client:
        signed_in(client)
        added = client.post(
            "/api/sources", json={"kind": "network", "target": "rtsp://10.0.0.1/a", "name": "A"}
        ).json()
        assert client.patch(f"/api/sources/{added['id']}", json={"name": "  "}).status_code == 422
        renamed = client.patch(f"/api/sources/{added['id']}", json={"name": " Front door "})
        assert renamed.json()["name"] == "Front door"
        assert client.patch("/api/sources/CAM-99", json={"name": "X"}).status_code == 404
        log = client.get("/api/audit").json()
        assert any(entry["action"] == "Rename source" for entry in log)


def test_a_computer_camera_is_saved_with_its_device_name(world, monkeypatch):
    import spyderweb.sources.devices as devices

    monkeypatch.setattr(devices, "list_cameras", lambda: [FACETIME])
    with LocalClient(create_app(world.settings, warm_up=False)) as client:
        signed_in(client)
        added = client.post("/api/sources", json={"kind": "live", "target": "0"}).json()
        assert added["id"] == "CAM-01" and added["name"] == FACETIME.name
        camera = client.app.state.runtime.db.get_camera("CAM-01")
        assert camera.device == "0" and camera.device_name == FACETIME.name


def insert_alert(db: Database, alert_id: str, source_id: str) -> None:
    db._write(
        """
        INSERT INTO alerts (id, subject_id, source_id, raised_at, updated_at, best_score,
                            best_quality, frames_seen, in_view_s, evidence_dir)
        VALUES (?, 'SUB-0001', ?, '2026-12-01T10:00:00', '2026-12-01T10:00:00', 0.6, 0.8,
                3, 1.0, '/nowhere')
        """,
        (alert_id, source_id),
    )
