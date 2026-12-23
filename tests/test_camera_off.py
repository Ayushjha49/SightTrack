"""This computer's camera turns on only when someone asks, and off when nobody is watching.

No real camera is ever opened: sources and the live watch are fakes, the list of computer
cameras is made up, and the face models are never loaded.
"""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
from starlette.websockets import WebSocketDisconnect

import spyderweb.api.runtime as runtime_module
from spyderweb.api.app import create_app
from spyderweb.api.auth import SIGNED_OUT
from spyderweb.api.pages import OpenPages
from spyderweb.api.runtime import (
    NOBODY_WATCHING,
    NOBODY_WATCHING_S,
    STARTS_WHEN_TURNED_ON,
    STOPPED_BY_OPERATOR,
    Runtime,
)
from spyderweb.sources.devices import CameraDevice
from spyderweb.storage.db import UPGRADES, Database
from test_accounts import all_rows
from test_alert_hours import make_current_release_database
from test_api import LocalClient, another, settings_in, signed_in
from test_camera_signal import FakeLive, FakeWatch, wait_until
from test_db_upgrades import version_of

GATE = "rtsp://10.0.0.5/gate"
FACETIME = CameraDevice(0, "FaceTime HD Camera")


class Camera(FakeLive):
    """A fake opened camera that remembers whether it was let go of (its light off)."""

    def __init__(self, spec: str):
        super().__init__(1_000_000, gap_s=0.02)
        self.spec = spec
        self.released = threading.Event()

    def close(self) -> None:
        self.released.set()


class World:
    def __init__(self, tmp_path, monkeypatch):
        self.settings = settings_in(tmp_path)
        self.opened: list[Camera] = []
        self.clock = SimpleNamespace(now=1000.0)
        monkeypatch.setattr(runtime_module, "LiveWatch", FakeWatch)
        monkeypatch.setattr(runtime_module, "RECONNECT_S", 0.05)
        monkeypatch.setattr(runtime_module, "open_source", self.open)
        monkeypatch.setattr(runtime_module, "list_cameras", lambda: [FACETIME])
        monkeypatch.setattr(Runtime, "rearm", lambda rt: None)  # no face models
        monkeypatch.setattr(Runtime, "engine", property(lambda rt: object()))
        monkeypatch.setattr(runtime_module, "OpenPages", lambda: OpenPages(self.time))

    def time(self) -> float:
        return self.clock.now

    def open(self, spec, *args, **kwargs) -> Camera:
        camera = Camera(spec)
        self.opened.append(camera)
        return camera

    @property
    def opened_specs(self) -> list[str]:
        return [c.spec for c in self.opened]

    def save_cameras(self) -> None:
        """A computer camera and a network camera, saved as running when SightTrack stopped."""
        rt = Runtime(self.settings)
        rt.add_source("live", "0", "Desk", "asha", device_name=FACETIME.name)
        rt.add_source("network", GATE, "Back gate", "asha")
        wait_until(lambda: all(s.status == "online" for s in rt.sources.values()))
        rt.shutdown()
        rt.db.close()
        self.opened.clear()

    def app(self, warm_up: bool = True):
        return create_app(self.settings, warm_up=warm_up)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def test_starting_the_server_never_opens_a_computer_camera(world):
    world.save_cameras()
    with LocalClient(world.app()) as client:
        rt = client.app.state.runtime
        desk, gate = rt.sources["CAM-01"], rt.sources["CAM-02"]
        wait_until(lambda: gate.status == "online")  # a network camera still starts by itself
        time.sleep(0.3)
        assert world.opened_specs == [GATE]
        assert (desk.status, desk.error) == ("off", STARTS_WHEN_TURNED_ON)

        owner = signed_in(client, "Asha", "owner")
        assert owner.put("/api/settings", json={"target_fpir": 0.002}).status_code == 200
        wait_until(lambda: rt.sources["CAM-02"].status == "online")
        time.sleep(0.3)
        assert world.opened_specs == [GATE, GATE]  # a settings change restarts only the gate
        assert rt.sources["CAM-01"].status == "off"

        [shown] = [s for s in owner.get("/api/sources").json() if s["id"] == "CAM-01"]
        assert shown["status"] == "off" and shown["keep_watching"] is False


def test_only_an_owner_turning_it_on_starts_it(world):
    world.save_cameras()
    with LocalClient(world.app()) as client:
        rt = client.app.state.runtime
        owner = signed_in(client, "Asha", "owner")
        staff = another(client, "Ben", "staff")
        refused = staff.post("/api/sources/CAM-01/reconnect")
        assert refused.status_code == 403
        assert refused.json()["detail"] == "This camera is off. Only an owner can turn it on."
        assert "0" not in world.opened_specs

        assert owner.post("/api/sources/CAM-01/reconnect").status_code == 200  # "Turn on"
        wait_until(lambda: rt.sources["CAM-01"].status == "online")
        assert world.opened_specs.count("0") == 1
        assert owner.post("/api/sources/CAM-01/stop").status_code == 200  # "Turn off"
        assert rt.sources["CAM-01"].status == "off"
        assert rt.sources["CAM-01"].error == STOPPED_BY_OPERATOR
        actions = [(e.operator, e.action) for e in rt.db.audit_log()][:2]
        assert actions == [("Asha", "Turn camera off"), ("Asha", "Turn camera on")]


def test_the_camera_is_turned_off_after_sixty_seconds_with_no_page_open(world):
    rt = Runtime(world.settings)
    try:
        desk = rt.add_source("live", "0", "Desk", "asha", device_name=FACETIME.name)
        gate = rt.add_source("network", GATE, "Back gate", "asha")
        wait_until(lambda: desk.status == "online" and gate.status == "online")
        camera = next(c for c in world.opened if c.spec == "0")

        rt.pages.opened()
        world.clock.now += 3600  # a page open all along: never turned off
        assert rt.turn_off_unwatched() == []
        rt.pages.closed()
        world.clock.now += NOBODY_WATCHING_S - 1
        assert rt.turn_off_unwatched() == []
        assert desk.status == "online" and not camera.released.is_set()

        world.clock.now += 1
        assert rt.turn_off_unwatched() == [desk]
        assert (desk.status, desk.error) == ("off", NOBODY_WATCHING)
        assert camera.released.wait(2)  # really let go of: the light goes off
        assert gate.status == "online"  # network cameras keep watching
        entry = rt.db.audit_log()[0]
        assert (entry.operator, entry.action) == ("system", "Turn camera off")

        # Nothing brings it back by itself: not time, a settings change or a reconnect wait.
        rt._restart_sources()
        time.sleep(0.3)
        assert world.opened_specs.count("0") == 1 and rt.sources[desk.id].status == "off"
    finally:
        rt.shutdown()
        rt.db.close()


def test_the_setting_is_kept_per_camera_owners_only_and_logged(world):
    world.save_cameras()
    with LocalClient(world.app(warm_up=False)) as client:
        rt = client.app.state.runtime
        owner = signed_in(client, "Asha", "owner")
        staff = another(client, "Ben", "staff")
        keep = {"keep_watching": True}
        assert staff.put("/api/sources/CAM-01/keep-watching", json=keep).status_code == 403
        changed = owner.put("/api/sources/CAM-01/keep-watching", json={"keep_watching": True})
        assert changed.status_code == 200 and changed.json()["keep_watching"] is True
        assert rt.sources["CAM-01"].status == "off"  # changing it starts nothing
        assert rt.db.get_camera("CAM-01").keep_watching is True
        entry = rt.db.audit_log()[0]
        assert (entry.operator, entry.action) == ("Asha", "Keep watching when closed")
        assert entry.outcome == "CAM-01 · Desk · on"
        logged = len(rt.db.audit_log())
        again = owner.put("/api/sources/CAM-01/keep-watching", json={"keep_watching": True})
        assert again.status_code == 200 and len(rt.db.audit_log()) == logged  # no change

        world.clock.now += 3600
        owner.post("/api/sources/CAM-01/reconnect")
        wait_until(lambda: rt.sources["CAM-01"].status == "online")
        assert rt.turn_off_unwatched() == []  # it keeps watching with nobody signed in
    assert world.opened_specs == ["0"]


def test_a_page_refresh_keeps_the_camera_on_and_signing_out_turns_it_off(world):
    world.save_cameras()
    with LocalClient(world.app(warm_up=False)) as client:
        rt = client.app.state.runtime
        owner = signed_in(client, "Asha", "owner")
        assert owner.post("/api/sources/CAM-01/reconnect").status_code == 200
        desk = rt.sources["CAM-01"]
        wait_until(lambda: desk.status == "online")

        with owner.websocket_connect("/api/ws") as page:
            assert page.receive_json()["type"] == "hello"
            assert rt.pages.count == 1
        wait_until(lambda: rt.pages.count == 0)  # the refresh closes the old connection
        world.clock.now += 2  # and the page opens a new one a moment later
        with owner.websocket_connect("/api/ws") as page:
            assert page.receive_json()["type"] == "hello"
            world.clock.now += 3600  # an hour on the page, changing pages inside it
            time.sleep(PAGE_CHECK)  # the server's own check runs meanwhile
            assert desk.status == "online"

            assert owner.post("/api/signout").status_code == 204
            with pytest.raises(WebSocketDisconnect) as closed:
                while True:
                    page.receive_json()
            assert closed.value.code == SIGNED_OUT
        wait_until(lambda: rt.pages.count == 0)
        world.clock.now += NOBODY_WATCHING_S - 5
        time.sleep(PAGE_CHECK)
        assert desk.status == "online"
        world.clock.now += 5
        wait_until(lambda: desk.status == "off")  # by the server's own check, every second
        assert desk.error == NOBODY_WATCHING
        assert world.opened[0].released.wait(2)


def test_a_closed_tab_with_the_session_still_valid_counts_as_nobody_watching(world):
    world.save_cameras()
    with LocalClient(world.app(warm_up=False)) as client:
        rt = client.app.state.runtime
        owner = signed_in(client, "Asha", "owner")
        owner.post("/api/sources/CAM-01/reconnect")
        wait_until(lambda: rt.sources["CAM-01"].status == "online")
        with owner.websocket_connect("/api/ws") as page:
            page.receive_json()
        wait_until(lambda: rt.pages.count == 0)
        world.clock.now += NOBODY_WATCHING_S
        wait_until(lambda: rt.sources["CAM-01"].status == "off")
        assert owner.get("/api/session").status_code == 200  # still signed in: only closed


def test_new_cameras_get_the_defaults(world):
    rt = Runtime(world.settings)
    try:
        desk = rt.add_source("live", "0", "Desk", "asha", device_name=FACETIME.name)
        gate = rt.add_source("network", GATE, "Back gate", "asha")
        assert (desk.keep_watching, gate.keep_watching) == (False, True)
        cameras = {c.id: c.keep_watching for c in rt.db.list_cameras()}
        assert cameras == {desk.id: False, gate.id: True}
    finally:
        rt.shutdown()
        rt.db.close()


def test_a_version_9_database_is_upgraded_with_nothing_lost(tmp_path):
    path = tmp_path / "data" / "spyder.db"
    path.parent.mkdir()
    make_current_release_database(path, tmp_path)  # with a stopped network camera
    old = Database(path, upgrades=UPGRADES[:7])  # the release with accounts: version 9
    with old._conn:
        old._conn.execute(
            "INSERT INTO cameras (id, name, kind, device, device_name, added_by, added_at)"
            " VALUES ('CAM-02', 'Desk', 'live', '0', 'FaceTime HD Camera', 'op.anna',"
            " '2026-12-01T09:00:00')"
        )
    old.add_account("Asha", "scrypt$hash", "owner", "tests")
    old.log("op.anna", "Add source", "CAM-02", "Desk")
    old.close()
    assert version_of(path) == 9
    before = all_rows(path)

    db = Database(path, upgrades=UPGRADES[:8])  # this step only: version 10
    try:
        assert version_of(path) == 10 and db.upgrade_copy is not None
        after = all_rows(path)
        assert {n: rows for n, rows in after.items() if n != "cameras"} == {
            n: rows for n, rows in before.items() if n != "cameras"
        }
        assert [row[:-1] for row in after["cameras"]] == before["cameras"]  # one new column
        assert {c.id: (c.kind, c.keep_watching, c.stopped) for c in db.list_cameras()} == {
            "CAM-01": ("network", True, True),
            "CAM-02": ("live", False, False),
        }
    finally:
        db.close()


PAGE_CHECK = runtime_module.PAGE_CHECK_S * 1.5
