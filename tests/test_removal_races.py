"""A removed person (or ended quick look) is never watched for again.

Each test stops a change to the face data half-way, at the worst moment (saved in the
database, not yet given to the cameras), removes the person meanwhile, then lets the change
finish. Afterwards nothing of them may be left: not in the database, not in the watchlist,
and no photo on disk. The removal must wait for the change rather than run in between.
"""

from __future__ import annotations

import threading
import time

import pytest

from test_photos import BLUE, RED2, client, photo  # noqa: F401

WAIT_S = 10


class Pause:
    """Stops a method right after it returns, until `go` is set."""

    def __init__(self, monkeypatch, obj, name: str):
        self.reached, self.go = threading.Event(), threading.Event()
        real = getattr(obj, name)

        def paused(*args, **kwargs):
            result = real(*args, **kwargs)
            self.reached.set()
            assert self.go.wait(WAIT_S), "the test never let the change finish"
            return result

        monkeypatch.setattr(obj, name, paused)


def in_thread(fn, *args, **kwargs) -> tuple[threading.Thread, list]:
    errors: list[BaseException] = []

    def run():
        try:
            fn(*args, **kwargs)
        except BaseException as error:  # noqa: BLE001 — reported by the test
            errors.append(error)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, errors


def race(pause: Pause, change, removal) -> list[BaseException]:
    """Run `change` until its pause, start `removal`, check it waits, then let both finish.
    Returns any errors, to be checked after what is left of the person."""
    changing, change_errors = in_thread(change)
    assert pause.reached.wait(WAIT_S), "the change never reached the pause"
    removing, removal_errors = in_thread(removal)
    time.sleep(0.3)
    assert removing.is_alive(), "the removal ran while the change was half-way"
    pause.go.set()
    changing.join(WAIT_S)
    removing.join(WAIT_S)
    assert not changing.is_alive() and not removing.is_alive()
    return change_errors + removal_errors


def assert_gone(rt, subject_id: str) -> None:
    assert rt.db.get_subject(subject_id) is None
    assert rt.db.list_photos(subject_id) == []
    templates = rt.db._conn.execute(
        "SELECT COUNT(*) FROM templates WHERE subject_id = ?", (subject_id,)
    ).fetchone()[0]
    assert templates == 0
    assert subject_id not in rt.watchlist.armed_ids
    folder = rt.data_dir / "subjects" / subject_id
    assert not folder.exists() or not any(folder.iterdir())


def test_removing_a_person_while_a_photo_is_being_added(client, monkeypatch):  # noqa: F811
    rt = client.rt
    new = photo(client.tmp / "uploads" / "new.jpg", RED2)
    pause = Pause(monkeypatch, rt.db, "add_photo")  # saved, not yet watched for
    errors = race(
        pause,
        lambda: rt.add_photo("SUB-0001", new, "asha", confirmed=False),
        lambda: rt.delete_subject("SUB-0001", "ben"),
    )
    assert_gone(rt, "SUB-0001")
    assert errors == []


def test_removing_a_person_while_a_photo_is_being_removed(client, monkeypatch):  # noqa: F811
    rt = client.rt
    rt.add_photo("SUB-0001", photo(client.tmp / "uploads" / "a.jpg", RED2), "asha", False)
    second = rt.db.list_photos("SUB-0001")[1].id
    pause = Pause(monkeypatch, rt.db, "remove_photo")  # saved, not yet watched for
    errors = race(
        pause,
        lambda: rt.remove_photo("SUB-0001", second, "asha"),
        lambda: rt.delete_subject("SUB-0001", "ben"),
    )
    assert_gone(rt, "SUB-0001")
    assert errors == []


def test_removing_a_person_while_everyone_is_armed_again(client, monkeypatch):  # noqa: F811
    rt = client.rt
    pause = Pause(monkeypatch, rt.db, "list_subjects")  # what a settings change or start-up does
    errors = race(pause, rt.rearm, lambda: rt.delete_subject("SUB-0001", "ben"))
    assert_gone(rt, "SUB-0001")
    assert errors == []


def test_removing_a_person_who_is_being_added(client, monkeypatch):  # noqa: F811
    rt = client.rt
    new = photo(client.tmp / "uploads" / "blue.jpg", BLUE)
    pause = Pause(monkeypatch, rt.db, "save_template")  # saved, not yet watched for
    errors = race(
        pause,
        lambda: rt.enrol(new, "Kofi Mensah", "asha", "", "", [], consent=True),
        lambda: rt.delete_subject("SUB-0002", "ben"),
    )
    assert_gone(rt, "SUB-0002")
    assert errors == []
    assert rt.watchlist.armed_ids == ["SUB-0001"]


def test_ending_a_quick_look_while_everyone_is_armed_again(client, monkeypatch):  # noqa: F811
    rt = client.rt
    quick = rt.quick_scan(photo(client.tmp / "uploads" / "q.jpg", BLUE), "asha")
    pause = Pause(monkeypatch, rt.db, "list_subjects")
    errors = race(pause, rt.rearm, lambda: rt.discard_quick_scan(quick.id, "asha"))
    assert quick.id not in rt.watchlist.armed_ids
    assert quick.id not in rt.quick_scans
    assert not quick.photo.exists()
    assert errors == []
    assert rt.watchlist.armed_ids == ["SUB-0001"]


@pytest.mark.parametrize("step", ["add", "remove"])
def test_a_finished_photo_change_is_kept_when_nobody_is_removed(client, step):  # noqa: F811
    """The lock changes nothing for one change at a time."""
    rt = client.rt
    rt.add_photo("SUB-0001", photo(client.tmp / "uploads" / "a.jpg", RED2), "asha", False)
    if step == "remove":
        rt.remove_photo("SUB-0001", rt.db.list_photos("SUB-0001")[1].id, "asha")
    expected = 2 if step == "add" else 1
    assert len(rt.db.list_photos("SUB-0001")) == expected
    assert rt.watchlist.armed_ids == ["SUB-0001"]
