"""Renaming a recorded video: owners change the name shown, never the file.

The new name is logged with the old one, an empty name is refused, and open pages are told
so they show it. Search results name the video by its recording, so they follow a rename,
and the search's log line uses the name shown, not the file name.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import spyderweb.api.runtime as runtime_module
from spyderweb.api.app import create_app
from spyderweb.types import SearchResult, TrackCandidate
from test_api import LocalClient, another, settings_in, signed_in
from test_photo_search import FakeEngine, add_video, finished, give_photo, search


@pytest.fixture
def owner(tmp_path, monkeypatch):
    # Faces are found without models, and no camera is ever opened.
    monkeypatch.setattr(runtime_module, "FaceEngine", FakeEngine)
    monkeypatch.setattr(runtime_module, "list_cameras", lambda *a, **k: [])
    with LocalClient(create_app(settings_in(tmp_path), warm_up=False)) as c:
        c.rt = c.app.state.runtime
        yield signed_in(c, "asha", "owner")


@pytest.fixture
def lobby(owner, tmp_path):
    """A video added as "Lobby", in the file Lobby.mp4."""
    recording_id = add_video(owner.rt, tmp_path, "Lobby")
    return recording_id, owner.rt.db.get_recording(recording_id).path


def rename(client, recording_id: str, name: str):
    return client.patch(f"/api/recordings/{recording_id}", json={"name": name})


def log_of(client, action: str) -> list[str]:
    return [e.outcome for e in client.rt.db.audit_log() if e.action == action]


def test_an_owner_renames_a_video_and_only_the_name_changes(owner, lobby, monkeypatch):
    recording_id, path = lobby
    before = (Path(path).read_bytes(), os.stat(path).st_mtime_ns)
    published = []
    monkeypatch.setattr(
        owner.rt.bus, "publish", lambda kind, **data: published.append((kind, data))
    )

    reply = rename(owner, recording_id, "  Front   door ")

    assert reply.status_code == 200
    assert reply.json()["name"] == "Front door"  # spaces tidied
    shown = {r["id"]: r["name"] for r in owner.get("/api/recordings").json()}
    assert shown[recording_id] == "Front door"
    stored = owner.rt.db.get_recording(recording_id)
    assert stored.path == path  # the file is never renamed or moved
    assert (Path(path).read_bytes(), os.stat(path).st_mtime_ns) == before
    assert log_of(owner, "Rename recording") == [f"{recording_id} · Lobby → Front door"]
    assert ("recording", {"action": "renamed", "id": recording_id}) in published


@pytest.mark.parametrize("name", ["", "   ", "\t\n"])
def test_an_empty_name_is_refused_and_nothing_changes(owner, lobby, name):
    recording_id, _ = lobby

    reply = rename(owner, recording_id, name)

    assert reply.status_code == 422
    assert reply.json()["detail"] == "The name can't be empty."
    assert owner.rt.db.get_recording(recording_id).name == "Lobby"
    assert log_of(owner, "Rename recording") == []


def test_a_name_over_60_characters_is_refused(owner, lobby):
    recording_id, _ = lobby
    reply = rename(owner, recording_id, "x" * 61)
    assert reply.status_code == 422 and "at most 60" in reply.json()["detail"]
    assert rename(owner, recording_id, "x" * 60).status_code == 200


def test_the_same_name_again_is_not_logged(owner, lobby):
    recording_id, _ = lobby
    assert rename(owner, recording_id, "Lobby").status_code == 200
    assert log_of(owner, "Rename recording") == []


def test_staff_cant_rename_and_an_unknown_video_is_not_found(owner, lobby):
    recording_id, _ = lobby
    staff = another(owner, "sam", "staff")
    assert rename(staff, recording_id, "Front door").status_code == 403
    assert owner.rt.db.get_recording(recording_id).name == "Lobby"
    assert rename(owner, "REC-9999", "Front door").status_code == 404


def test_search_results_and_the_search_log_show_the_new_name(owner, lobby, monkeypatch):
    recording_id, _ = lobby
    match = TrackCandidate("Lobby.mp4", 1, 0, 2.0, 0.6, 0.8, 1, (0, 0, 9, 9), 1.0, 3.0)
    result = SearchResult("s", "PS-x", "arcface_r50", 0.36, 0.01, 10, 0.6, [match])
    monkeypatch.setattr(
        runtime_module, "load_or_index", lambda *a, **k: ([], SimpleNamespace(faces_rejected=0))
    )
    monkeypatch.setattr(runtime_module, "search_tracks", lambda *a, **k: result)
    monkeypatch.setattr(runtime_module, "video_info", lambda p: SimpleNamespace(duration_s=10.0))
    assert rename(owner, recording_id, "Front door").status_code == 200

    photo = give_photo(owner).json()
    scan = finished(owner, search(owner, photo["id"], [recording_id]).json()["id"])

    # Results point at the recording, so the page shows its name now, whatever the file is.
    [appearance] = scan["result"]["appearances"]
    assert appearance["recording_id"] == scan["result"]["candidates"][0]["recording_id"]
    assert appearance["recording_id"] == recording_id
    assert log_of(owner, "Search with a photo") == ["Front door · 1 appearance(s) · best 60%"]
