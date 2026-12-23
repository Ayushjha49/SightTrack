"""Alert hours for each camera: quiet sightings outside them, decided once by the server."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

import pytest

import spyderweb.api.runtime as runtime_module
from spyderweb.api.app import create_app
from spyderweb.storage.db import SCHEMA_VERSION, UPGRADES, Database
from spyderweb.watch.alerts import LiveAlert
from spyderweb.watch.hours import AlertHours, outside_hours, parse_hours, within
from spyderweb.watch.runner import LiveWatch
from test_api import LocalClient, signed_in
from test_camera_signal import FakeWatch, wait_until
from test_live_watch import SUBJECT, FakeEngine, FakeSource, face, setup  # noqa: F401
from test_saved_cameras import ADDRESS, World

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)
# The week of 21 December 2026 starts on a Monday.
DATE = {MON: 21, TUE: 22, WED: 23, THU: 24, FRI: 25, SAT: 26, SUN: 27}


def at(day: int, hhmm: str, next_week: bool = False) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime(2026, 12, DATE[day] + (7 if next_week else 0), h, m)


def hours(days, start, end) -> AlertHours:
    found = parse_hours({"days": list(days), "start": start, "end": end})
    assert found is not None
    return found


# The rule ------------------------------------------------------------------------------


def test_always_is_the_default_and_never_quiet():
    assert parse_hours(None) is None and parse_hours("always") is None
    assert within(None, at(SUN, "03:00"))
    assert not outside_hours(None, "2026-12-27T03:00:00")


def test_a_daytime_range_at_both_edges():
    weekdays = hours([MON, TUE, WED, THU, FRI], "08:00", "18:00")
    assert not within(weekdays, at(MON, "07:59"))
    assert within(weekdays, at(MON, "08:00"))  # the start time is inside
    assert within(weekdays, at(MON, "17:59"))
    assert not within(weekdays, at(MON, "18:00"))  # the end time is not
    assert not within(weekdays, at(SAT, "10:00"))
    assert within(weekdays, datetime(2026, 12, 25, 17, 59, 59))  # seconds don't matter


def test_a_range_past_midnight_belongs_to_the_day_it_starts():
    friday_night = hours([FRI], "22:00", "06:00")
    assert not within(friday_night, at(FRI, "21:59"))
    assert within(friday_night, at(FRI, "22:00"))
    assert within(friday_night, at(FRI, "23:59"))
    assert within(friday_night, at(SAT, "00:00"))  # Saturday morning is Friday's range
    assert within(friday_night, at(SAT, "05:59"))
    assert not within(friday_night, at(SAT, "06:00"))
    assert not within(friday_night, at(FRI, "03:00"))  # Thursday's range, not chosen
    assert not within(friday_night, at(SAT, "22:00"))


def test_the_last_day_of_the_week_runs_into_monday():
    sunday_night = hours([SUN], "22:00", "06:00")
    assert within(sunday_night, at(SUN, "22:00"))
    assert within(sunday_night, at(MON, "00:00", next_week=True))
    assert within(sunday_night, at(MON, "05:59", next_week=True))
    assert not within(sunday_night, at(MON, "06:00", next_week=True))
    assert not within(sunday_night, at(MON, "22:00", next_week=True))
    assert not within(sunday_night, at(SUN, "03:00"))  # that is Saturday's range

    monday_night = hours([MON], "22:00", "06:00")
    assert not within(monday_night, at(MON, "03:00"))  # Sunday's range, not chosen
    assert within(monday_night, at(TUE, "03:00"))

    sunday = hours([SUN], "09:00", "17:00")
    assert within(sunday, at(SUN, "16:59"))
    assert not within(sunday, at(MON, "10:00", next_week=True))


@pytest.mark.parametrize(
    ("raw", "words"),
    [
        ({"days": [MON], "start": "09:00", "end": "09:00"}, "the same"),
        ({"days": [], "start": "09:00", "end": "17:00"}, "at least one day"),
        ({"start": "09:00", "end": "17:00"}, "at least one day"),
        ({"days": [7], "start": "09:00", "end": "17:00"}, "aren’t valid"),
        ({"days": [True], "start": "09:00", "end": "17:00"}, "aren’t valid"),
        ({"days": [MON], "start": "24:00", "end": "17:00"}, "hours and minutes"),
        ({"days": [MON], "start": "9:00", "end": "17:00"}, "hours and minutes"),
        ({"days": [MON], "start": "09:00"}, "hours and minutes"),
        ("weekdays", "Always"),
    ],
)
def test_hours_that_make_no_sense_are_refused_in_plain_words(raw, words):
    with pytest.raises(ValueError, match=words):
        parse_hours(raw)


def test_repeated_days_are_kept_once_and_sorted():
    assert hours([SUN, MON, MON], "22:00", "06:00").days == (MON, SUN)
    assert hours([MON, TUE], "22:00", "06:00").words() == "Mon, Tue 22:00–06:00"


# Decided once, when the sighting is first made ------------------------------------------


def live_alert(raised_at: str = "2026-12-23T10:00:00", frames: int = 1) -> LiveAlert:
    return LiveAlert("ALT-0001", "SUB-0001", "CAM-01", raised_at, 0, frames, 0.6, 0.8, 0,
                     frames_seen=frames)  # fmt: skip


def test_the_saved_answer_never_changes_on_later_updates(tmp_path):
    db = Database(tmp_path / "db.sqlite")
    db.upsert_alert(live_alert(), tmp_path / "e", quiet=True)
    db.upsert_alert(live_alert(frames=5), tmp_path / "e", quiet=False)  # seen again
    stored = db.get_alert("ALT-0001")
    assert stored.quiet is True and stored.frames_seen == 5

    db.upsert_alert(LiveAlert("ALT-0002", "SUB-0001", "CAM-01", "2026-12-23T10:00:00",
                              0, 1, 0.6, 0.8, 0), tmp_path / "f")  # fmt: skip
    db.upsert_alert(LiveAlert("ALT-0002", "SUB-0001", "CAM-01", "2026-12-23T10:00:00",
                              0, 2, 0.6, 0.8, 0), tmp_path / "f", quiet=True)  # fmt: skip
    assert db.get_alert("ALT-0002").quiet is False  # can't turn quiet later either
    db.close()


def test_the_watch_asks_only_once_per_sighting(setup):  # noqa: F811
    settings, db, watchlist = setup
    script = {i: [face(SUBJECT, 20 + i * 5)] for i in range(10)}
    asked: list[str] = []

    def quiet_for(alert: LiveAlert) -> bool:
        asked.append(alert.alert_id)
        return len(asked) == 1  # only the first answer may count

    watch = LiveWatch(FakeEngine(script), watchlist, db, settings, quiet_for=quiet_for)
    watch.run(FakeSource(10))
    [stored] = db.list_alerts()
    assert asked == [stored.id]
    assert stored.quiet is True and stored.frames_seen == 10


def test_a_watch_without_hours_saves_nothing_quiet(setup):  # noqa: F811
    settings, db, watchlist = setup
    script = {i: [face(SUBJECT, 20 + i * 5)] for i in range(3)}
    LiveWatch(FakeEngine(script), watchlist, db, settings).run(FakeSource(3))
    assert db.list_alerts()[0].quiet is False


# On the camera: kept, applied at once, logged ------------------------------------------


class HoursWorld(World):
    """Keeps each started watch's `quiet_for`, as the runtime gave it."""

    def __init__(self, tmp_path, monkeypatch):
        super().__init__(tmp_path, monkeypatch)
        self.asks: list = []
        world = self

        class Watch(FakeWatch):
            def __init__(self, *args, quiet_for=None, **kwargs):
                super().__init__(*args, **kwargs)
                world.asks.append(quiet_for)

        monkeypatch.setattr(runtime_module, "LiveWatch", Watch)


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = HoursWorld(tmp_path, monkeypatch)
    yield w
    w.close()


NIGHTS = {"days": [FRI, SAT, SUN], "start": "22:00", "end": "06:00"}


def test_the_runtime_uses_the_sightings_own_time_and_the_hours_as_they_are_now(world):
    rt = world.runtime()
    gate = rt.add_source("network", ADDRESS, "Back gate", "asha")
    wait_until(lambda: gate.status == "online")
    rt.set_alert_hours(gate.id, NIGHTS)
    quiet_for = world.asks[-1]
    assert quiet_for(live_alert("2026-12-27T23:00:00")) is False  # Sunday night: rings
    assert quiet_for(live_alert("2026-12-28T05:59:00")) is False  # Monday morning: Sunday's
    assert quiet_for(live_alert("2026-12-28T06:00:00")) is True
    assert quiet_for(live_alert("2026-12-23T12:00:00")) is True  # Wednesday noon: quiet

    rt.set_alert_hours(gate.id, None)  # back to always: applies to the next sighting at once
    assert quiet_for(live_alert("2026-12-23T12:00:00")) is False


def test_hours_survive_restart_rename_reconnect_and_settings_changes(world):
    rt = world.runtime()
    gate = rt.add_source("network", ADDRESS, "Back gate", "asha")
    yard = rt.add_source("network", "rtsp://10.0.0.7/yard", "Yard", "asha")
    wait_until(lambda: gate.status == "online" and yard.status == "online")
    assert rt.source_payload(gate)["alert_hours"] is None  # "Always" by default

    rt.set_alert_hours(gate.id, NIGHTS)
    expected = {"days": [FRI, SAT, SUN], "start": "22:00", "end": "06:00"}
    rt.rename_source(gate.id, "Back gate, left")
    rt.orient_source(gate.id, mirror=True, rotate180=False)
    rt.reconnect_source(gate.id)
    assert rt.source_payload(rt.sources[gate.id])["alert_hours"] == expected
    rt._restart_sources(keep_alerts=False)  # what a settings change does
    assert rt.source_payload(rt.sources[gate.id])["alert_hours"] == expected
    # the watch started after the reconnect uses them too
    assert world.asks[-1] is not None
    rt.stop_source(gate.id)

    rt = world.restart(rt)
    assert rt.source_payload(rt.sources[gate.id])["alert_hours"] == expected
    assert rt.source_payload(rt.sources[yard.id])["alert_hours"] is None
    rt.reconnect_source(gate.id)  # a stopped camera started again keeps them
    assert rt.sources[gate.id].alert_hours == parse_hours(NIGHTS)
    assert rt.db.get_camera(gate.id).name == "Back gate, left"


def test_setting_hours_in_the_app_checks_them_and_logs_each_change(world):
    with LocalClient(create_app(world.settings, warm_up=False)) as client:
        signed_in(client)
        cam = client.post(
            "/api/sources", json={"kind": "network", "target": "rtsp://10.0.0.1/a", "name": "A"}
        ).json()["id"]
        url = f"/api/sources/{cam}/alert-hours"

        bad = client.put(url, json={"hours": {"days": [MON], "start": "09:00", "end": "09:00"}})
        assert bad.status_code == 422 and "the same" in bad.json()["detail"]
        none = client.put(url, json={"hours": {"days": [], "start": "09:00", "end": "17:00"}})
        assert none.status_code == 422 and "at least one day" in none.json()["detail"]
        assert client.put("/api/sources/CAM-99/alert-hours", json={}).status_code == 404

        saved = client.put(url, json={"hours": NIGHTS})
        assert saved.status_code == 200
        assert saved.json()["alert_hours"] == {"days": [4, 5, 6], "start": "22:00", "end": "06:00"}
        assert client.put(url, json={"hours": NIGHTS}).status_code == 200  # no change
        listed = client.get("/api/sources").json()
        assert listed[0]["alert_hours"]["start"] == "22:00"
        assert client.put(url, json={"hours": None}).json()["alert_hours"] is None

        log = [e for e in client.get("/api/audit").json() if e["action"] == "Alert hours"]
        assert [e["outcome"] for e in log] == [
            f"{cam} · Fri, Sat, Sun 22:00–06:00 → always",
            f"{cam} · always → Fri, Sat, Sun 22:00–06:00",
        ]
        assert all(e["operator"] for e in log)


def test_a_quiet_sighting_stays_quiet_when_loaded_again(world):
    with LocalClient(create_app(world.settings, warm_up=False)) as client:
        signed_in(client)
        db = client.app.state.runtime.db
        db.upsert_alert(live_alert("2026-12-23T12:00:00"), world.data / "evidence" / "x", True)
        for _ in range(2):  # a refresh, then a reconnect, load it the same way
            [listed] = client.get("/api/alerts").json()
            assert listed["quiet"] is True
            assert client.get("/api/alerts/ALT-0001").json()["quiet"] is True


# The upgrade --------------------------------------------------------------------------


def make_current_release_database(path, tmp_path) -> None:
    """A database as the version before Stage 3 wrote it (version 4), with real rows."""
    old = Database(path, upgrades=UPGRADES[:2])
    with old._conn:
        old._conn.execute(
            "INSERT INTO subjects (id, name, alias, notes, tags, created_at, created_by, quality,"
            " photos, consent_by, consent_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("SUB-0001", "Bina Maharjan", "Bee", "Private note", json.dumps(["staff"]),
             "2026-10-01T09:00:00", "op.anna", 0.7,
             json.dumps([str(tmp_path / "a.jpg"), str(tmp_path / "b.jpg")]),
             "op.anna", "2026-10-01T09:00:00"),
        )  # fmt: skip
        old._conn.execute(
            "INSERT INTO cameras (id, name, kind, device, mirror, rotate180, stopped, added_by,"
            " added_at) VALUES ('CAM-01', 'Back gate', 'network', NULL, 1, 0, 1, 'op.anna',"
            " '2026-10-01T09:00:00')"
        )
        old._conn.execute(
            "INSERT INTO recordings (id, name, path, camera, duration_s, added_at) VALUES"
            " ('REC-0001', 'Lobby', '/v/lobby.mp4', 'Lobby', 12.5, '2026-10-01T09:00:00')"
        )
        old._conn.execute(  # an answer given before who answered was recorded
            "INSERT INTO alerts (id, subject_id, source_id, raised_at, updated_at, best_score,"
            " best_quality, frames_seen, in_view_s, status, resolved_at, evidence_dir) VALUES"
            " ('ALT-0001', 'SUB-0001', 'CAM-01', '2026-12-01T10:00:00', '2026-12-01T10:00:09',"
            " 0.61, 0.8, 4, 2.5, 'confirmed', '2026-12-01T10:05:00', ?)",
            (str(tmp_path / "evidence" / "ALT-0001"),),
        )
    old.log("op.anna", "Confirm", "SUB-0001", "ALT-0001 confirmed")
    old.close()


def table_rows(path) -> dict[str, list[dict]]:
    with sqlite3.connect(path) as conn:
        conn.row_factory = sqlite3.Row
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {
            n: [dict(r) for r in conn.execute(f"SELECT * FROM {n} ORDER BY rowid")]  # noqa: S608
            for n in names
            if not n.startswith("sqlite_")
        }


def test_a_database_from_the_current_release_is_upgraded_with_nothing_lost(tmp_path):
    path = tmp_path / "spyder.db"
    make_current_release_database(path, tmp_path)
    before = table_rows(path)
    assert all(before[t] for t in ("subjects", "cameras", "recordings", "alerts", "audit"))

    db = Database(path)
    after = table_rows(path)
    # Every row and every old value is still there; new columns only add to them.
    for table, rows in before.items():
        assert len(after[table]) == len(rows), table
        for old_row, new_row in zip(rows, after[table], strict=True):
            assert {k: new_row[k] for k in old_row} == old_row, table
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert list(tmp_path.glob("spyder-v4-copy-*.db")), "no copy was made before upgrading"

    # And what the new versions add has sensible values for the old rows.
    alert = db.get_alert("ALT-0001")
    assert alert.status == "confirmed" and alert.answered_by is None and alert.revision == 0
    assert alert.quiet is False and alert.photos_deleted_at is None
    camera = db.get_camera("CAM-01")
    assert camera.alert_hours is None and camera.name == "Back gate" and camera.mirror
    person = db.get_subject("SUB-0001")
    assert [p.main for p in person.photo_list] == [True, False]
    assert person.notes == "Private note" and person.consent_by == "op.anna"
    assert [e.action for e in db.audit_log()] == ["Confirm"]
    db.close()
