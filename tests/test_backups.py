"""Encrypted backups and restoring them (Stage 4, part 4)."""

from __future__ import annotations

import io
import json
import os
import secrets
import shutil
import sqlite3
import stat
import subprocess
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import spyderweb.backup.backups as backups_module
import spyderweb.backup.format as fmt
from spyderweb.api.app import create_app
from spyderweb.backup.backups import KEEP, LEFT_OUT, filevault_status, made_by_us
from spyderweb.backup.format import (
    CUT_SHORT,
    DAMAGED,
    MAGIC,
    NEWER_FORMAT,
    NOT_A_BACKUP,
    WRONG_PASSWORD,
    BackupError,
    ChunkReader,
    EncryptingWriter,
    decrypted_chunks,
    new_keys,
    open_private_key,
    read_header,
)
from spyderweb.backup.restore import SERVER_RUNNING, check_backup, restore, unignored_in_git
from spyderweb.cli import app as cli
from spyderweb.config import PROJECT_ROOT
from spyderweb.storage.db import SCHEMA_VERSION
from spyderweb.watch.alerts import LiveAlert
from test_api import LocalClient, settings_in, signed_in

BACKUP_PW = "a long backup passphrase"
PHOTO = b"\xff\xd8 the photo of Bina " + secrets.token_bytes(64)
SIGHTING = b"\xff\xd8 a sighting photo " + secrets.token_bytes(64)
ADDRESS = "rtsp://admin:camera-secret@10.0.0.9/stream"
VIDEO = b"a recorded video " + secrets.token_bytes(64)


@pytest.fixture(autouse=True)
def quick_scrypt(monkeypatch):
    """Opening a key costs half a second on purpose; tests use a cheaper setting (the cost is
    saved in each file, so files made here open the same way)."""
    monkeypatch.setattr(fmt, "SCRYPT_N", 2**12)


# The file format -------------------------------------------------------------------------


def seal(data: bytes, keys: dict, chunk: int = 64) -> bytes:
    out = io.BytesIO()
    original = fmt.CHUNK_SIZE
    fmt.CHUNK_SIZE = chunk
    try:
        writer = EncryptingWriter(out, keys, {"schema_version": SCHEMA_VERSION})
        writer.write(data)
        writer.finish()
    finally:
        fmt.CHUNK_SIZE = original
    return out.getvalue()


def unseal(blob: bytes, password: str = BACKUP_PW) -> bytes:
    source = io.BytesIO(blob)
    header, header_hash = read_header(source)
    private = open_private_key(header["keys"], password)
    return b"".join(decrypted_chunks(source, header, header_hash, private))


@pytest.fixture(scope="module")
def keys():
    fmt_n = fmt.SCRYPT_N
    fmt.SCRYPT_N = 2**12
    try:
        return new_keys(BACKUP_PW)
    finally:
        fmt.SCRYPT_N = fmt_n


def test_what_is_sealed_opens_with_the_password_and_only_with_it(keys):
    data = secrets.token_bytes(1000)
    blob = seal(data, keys)
    assert unseal(blob) == data
    assert data not in blob and b"Bina" not in seal(b"Bina Maharjan", keys)
    with pytest.raises(BackupError, match=WRONG_PASSWORD):
        unseal(blob, "not the backup password")


def test_each_file_has_its_own_key(keys):
    data = b"the same contents" * 10
    first, second = seal(data, keys), seal(data, keys)
    assert first != second
    h1, h2 = read_header(io.BytesIO(first))[0], read_header(io.BytesIO(second))[0]
    assert h1["file_key"]["wrapped"] != h2["file_key"]["wrapped"]


def chunk_spans(blob: bytes) -> list[tuple[int, int]]:
    size = int.from_bytes(blob[len(MAGIC) : len(MAGIC) + 4], "big")
    at = len(MAGIC) + 4 + size
    spans = []
    while at < len(blob):
        length = int.from_bytes(blob[at : at + 4], "big")
        spans.append((at, at + 5 + length))
        at += 5 + length
    return spans


def test_a_changed_byte_anywhere_is_refused(keys):
    blob = seal(secrets.token_bytes(500), keys)
    spans = chunk_spans(blob)
    places = [len(MAGIC) + 30, spans[0][0] + 10, spans[3][0] + 7, len(blob) - 1]
    for place in places:
        changed = bytearray(blob)
        changed[place] ^= 0x01
        with pytest.raises(BackupError) as refused:
            unseal(bytes(changed))
        assert str(refused.value) in (DAMAGED, WRONG_PASSWORD, CUT_SHORT), place


def test_a_file_cut_short_is_refused_wherever_it_ends(keys):
    blob = seal(secrets.token_bytes(500), keys)
    spans = chunk_spans(blob)
    for end in (5, len(MAGIC) + 2, len(MAGIC) + 40, spans[0][0] + 3, spans[2][1], len(blob) - 1):
        with pytest.raises(BackupError) as refused:
            unseal(blob[:end])
        assert str(refused.value) == CUT_SHORT, end
    # Cut exactly between chunks: the last chunk is missing.
    with pytest.raises(BackupError, match="incomplete"):
        unseal(blob[: spans[-2][1]])


def test_chunks_in_another_order_or_repeated_are_refused(keys):
    blob = seal(secrets.token_bytes(500), keys)
    spans = chunk_spans(blob)
    head = blob[: spans[0][0]]
    parts = [blob[a:b] for a, b in spans]
    swapped = head + parts[1] + parts[0] + b"".join(parts[2:])
    repeated = head + parts[0] + parts[0] + b"".join(parts[1:])
    dropped = head + parts[0] + b"".join(parts[2:])
    for bad in (swapped, repeated, dropped):
        with pytest.raises(BackupError, match="changed or damaged"):
            unseal(bad)


def test_anything_added_after_the_end_is_refused(keys):
    blob = seal(b"x" * 100, keys)
    with pytest.raises(BackupError, match="changed or damaged"):
        unseal(blob + b"more")


def test_a_chunk_from_another_backup_is_refused(keys):
    one, other = seal(b"a" * 300, keys), seal(b"a" * 300, keys)
    s1, s2 = chunk_spans(one), chunk_spans(other)
    mixed = one[: s1[1][0]] + other[s2[1][0] : s2[1][1]] + one[s1[1][1] :]
    with pytest.raises(BackupError, match="changed or damaged"):
        unseal(mixed)


def test_not_a_backup_and_newer_formats_are_named(keys):
    with pytest.raises(BackupError, match=NOT_A_BACKUP):
        unseal(b"PK\x03\x04 a zip file, not a backup at all")
    blob = seal(b"x", keys)
    size = int.from_bytes(blob[len(MAGIC) : len(MAGIC) + 4], "big")
    header = json.loads(blob[len(MAGIC) + 4 : len(MAGIC) + 4 + size])
    header["format"] = 99
    newer = json.dumps(header).encode()
    with pytest.raises(BackupError, match="newer version"):
        unseal(MAGIC + len(newer).to_bytes(4, "big") + newer)
    assert "newer version" in NEWER_FORMAT


def test_the_private_key_is_kept_only_sealed():
    made = new_keys(BACKUP_PW)
    assert set(made["private"]) == {"kdf", "n", "r", "p", "salt", "nonce", "sealed"}
    private = open_private_key(made, BACKUP_PW)
    from cryptography.hazmat.primitives import serialization

    raw = private.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    assert raw.hex() not in json.dumps(made) and fmt._b64(raw) not in json.dumps(made)


def test_the_real_key_cost_is_used_outside_tests(monkeypatch):
    monkeypatch.setattr(fmt, "SCRYPT_N", 2**17)
    made = new_keys(BACKUP_PW)
    assert (made["private"]["n"], made["private"]["r"]) == (2**17, 8)


# Making backups ----------------------------------------------------------------------------


class World:
    """A server with a person, a sighting, a camera address, a changed setting, a calibration
    file, a recorded video, a cache file and a quick look photo."""

    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.settings = settings_in(tmp_path / "home")
        self.folder = tmp_path / "usb"
        self.folder.mkdir()
        self.client = LocalClient(create_app(self.settings, warm_up=False))
        self.client.__enter__()
        signed_in(self.client, "Asha", "owner")
        self.rt = self.client.app.state.runtime
        self.data = self.rt.data_dir
        photo = self.data / "subjects" / "SUB-0001" / "ref_1.jpg"
        photo.parent.mkdir(parents=True)
        photo.write_bytes(PHOTO)
        self.rt.db.add_subject("SUB-0001", "Bina Maharjan", "Asha", 0.7, [photo], consent_by="Asha")
        evidence = self.data / "evidence" / "ALT-0001"
        evidence.mkdir(parents=True)
        (evidence / "face.jpg").write_bytes(SIGHTING)
        self.rt.db.upsert_alert(
            LiveAlert("ALT-0001", "SUB-0001", "CAM-01", "2026-12-20T10:00:00", 0, 1, 0.5, 0.7, 0),
            evidence,
        )
        self.rt.db.add_camera("network", "Front door", "Asha")
        self.rt.addresses.set("CAM-01", ADDRESS)
        assert self.client.put("/api/settings", json={"target_fpir": 0.001}).status_code == 200
        self.calibration = self.settings.paths.resolve(self.settings.paths.calibration_file)
        self.calibration.write_text("{ }\n")  # an empty calibration, as a file of its own
        video = self.data / "recordings" / "lobby.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(VIDEO)
        self.rt.db.add_recording(video, "Lobby", "Lobby", 12.5)
        cache = self.settings.paths.resolve(self.settings.paths.index_cache_dir) / "x.npz"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(b"cache " + VIDEO)
        quick = self.data / "quickscans" / "QS-ABC123.jpg"
        quick.parent.mkdir(parents=True)
        quick.write_bytes(b"quick look " + PHOTO)

    def enable(self, password=BACKUP_PW, folder=None):
        return self.client.post(
            "/api/backups/enable",
            json={
                "folder": str(folder or self.folder),
                "password": password,
                "password_again": password,
            },
        )

    def wait(self):
        deadline = time.monotonic() + 20
        while self.rt.backups.running and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not self.rt.backups.running

    def close(self):
        self.client.__exit__(None, None, None)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.close()


def contents(path: Path, password=BACKUP_PW) -> dict[str, bytes]:
    import tarfile

    with open(path, "rb") as source:
        header, header_hash = read_header(source)
        private = open_private_key(header["keys"], password)
        reader = ChunkReader(decrypted_chunks(source, header, header_hash, private))
        with tarfile.open(fileobj=reader, mode="r|") as tar:
            found = {m.name: tar.extractfile(m).read() for m in tar}
        reader.drain()
    return found


def test_turning_on_needs_a_folder_outside_the_data_folder_and_a_long_password(world):
    inside = world.data / "backups"
    inside.mkdir()
    refused = world.enable(folder=inside).json()["detail"]
    assert "inside SightTrack’s data folder" in refused
    assert "inside" in world.enable(folder=world.data).json()["detail"]
    assert (
        "There is no folder" in world.enable(folder=world.tmp / "not-plugged-in").json()["detail"]
    )
    assert "at least 10" in world.enable(password="short").json()["detail"]
    different = world.client.post(
        "/api/backups/enable",
        json={"folder": str(world.folder), "password": BACKUP_PW, "password_again": "x" * 12},
    )
    assert "different" in different.json()["detail"]
    assert world.client.get("/api/backups").json()["enabled"] is False


def test_one_encrypted_file_holds_the_data_but_not_videos_or_the_cache(world):
    assert world.enable().status_code == 200  # the first backup starts at once
    world.wait()
    status = world.client.get("/api/backups").json()
    assert status["enabled"] and status["warning"] is None and status["left_out"] == LEFT_OUT
    [made] = status["files"]
    path = world.folder / made["name"]
    assert status["last_success"]["file"] == made["name"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in world.folder.iterdir()] == [made["name"]]  # no temporary file

    blob = path.read_bytes()
    for secret in (PHOTO, SIGHTING, ADDRESS.encode(), b"Bina Maharjan", VIDEO):
        assert secret not in blob  # encrypted, not just packed

    inside = contents(path)
    assert inside["data/subjects/SUB-0001/ref_1.jpg"] == PHOTO
    assert inside["data/evidence/ALT-0001/face.jpg"] == SIGHTING
    assert ADDRESS in inside["data/camera-addresses.json"].decode()
    assert json.loads(inside["data/settings.json"])["target_fpir"] == 0.001
    assert inside["calibration.json"] == world.calibration.read_bytes()
    assert "data/backup.json" in inside
    names = set(inside)
    assert not any("recordings" in n or "quickscans" in n or "cache" in n for n in names)
    db = sqlite3.connect(":memory:")
    db.deserialize(inside["data/spyder.db"])
    assert db.execute("SELECT name FROM subjects").fetchall() == [("Bina Maharjan",)]
    assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_the_backup_password_is_never_saved(world):
    world.enable()
    world.wait()
    world.client.post("/api/backups/run")
    world.wait()
    holders = [
        p
        for root in (world.tmp,)
        for p in root.rglob("*")
        if p.is_file() and BACKUP_PW.encode() in p.read_bytes()
    ]
    assert holders == []
    config = json.loads((world.data / "backup.json").read_text())
    assert BACKUP_PW not in json.dumps(config)


def test_a_backup_that_fails_half_way_leaves_nothing_and_says_why(world, monkeypatch):
    world.enable()
    world.wait()
    [first] = world.rt.backups.files()

    def broken(self, tar):
        tar.addfile(__import__("tarfile").TarInfo("data/part"), io.BytesIO(b""))
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backups_module.Backups, "_add_contents", broken)
    assert world.client.post("/api/backups/run").status_code == 202
    world.wait()
    assert sorted(p.name for p in world.folder.iterdir()) == [first.name]  # no partial file
    status = world.client.get("/api/backups").json()
    assert status["last_failure"]["reason"] == "The backup drive is full."
    assert status["warning"] == "The last backup didn’t work: The backup drive is full."
    log = world.client.get("/api/audit").json()
    assert log[0]["action"] == "Backup failed"


def test_what_a_crash_left_is_cleaned_up_and_was_never_readable(world):
    world.enable()
    world.wait()
    left = world.folder / ".sighttrack-backup-20261201-101010.partial"
    left.write_bytes(MAGIC + b"half of an encrypted file")
    world.client.post("/api/backups/run")
    world.wait()
    assert not left.exists()
    assert all(made_by_us(p) for p in world.folder.iterdir())


def test_the_newest_seven_are_kept_and_nothing_else_is_touched(world):
    world.enable()
    world.wait()
    notes = world.folder / "my notes.txt"
    notes.write_text("mine")
    lookalike = world.folder / "sighttrack-backup-20200101-000000.sightbackup"
    lookalike.write_bytes(b"not made by SightTrack")
    clock = [world.rt.backups.clock()]
    world.rt.backups.clock = lambda: clock[0]
    for _ in range(9):
        clock[0] += timedelta(hours=1)
        world.rt.backups.make("Asha")
    kept = world.rt.backups.files()
    assert len(kept) == KEEP
    assert kept[-1].name.startswith("sighttrack-backup-" + clock[0].strftime("%Y%m%d-%H%M%S"))
    assert notes.exists() and lookalike.exists()


def test_back_up_now_doesnt_hold_up_cameras_or_alerts(world, monkeypatch):
    world.enable()
    world.wait()
    release, inside = threading.Event(), threading.Event()
    original = backups_module._add_file

    def slow(tar, name, path):
        inside.set()
        release.wait(5)
        original(tar, name, path)

    monkeypatch.setattr(backups_module, "_add_file", slow)
    started = time.monotonic()
    assert world.client.post("/api/backups/run").status_code == 202
    assert time.monotonic() - started < 1  # the answer doesn't wait for the backup
    assert inside.wait(5)
    started = time.monotonic()
    world.rt.db.log("system", "Alert", "SUB-0001", "an alert while a backup is made")
    world.client.get("/api/alerts")
    assert time.monotonic() - started < 0.5  # the database is free
    again = world.client.post("/api/backups/run")
    assert again.status_code == 409 and "being made already" in again.text
    release.set()
    world.wait()


def test_one_backup_a_day_by_itself(world):
    world.enable()
    world.wait()
    backups = world.rt.backups
    now = [backups.clock()]
    backups.clock = lambda: now[0]
    assert not backups.due()
    now[0] += timedelta(hours=23)
    assert not backups.due()
    now[0] += timedelta(hours=2)
    assert backups.due()
    backups._update(last_failure={"at": now[0].isoformat(), "reason": "x"})
    assert not backups.due()  # a failed one is tried again an hour later, not at once
    now[0] += timedelta(hours=1, minutes=1)
    assert backups.due()


def test_owners_are_warned_when_no_backup_has_worked_for_three_days(world):
    world.enable()
    world.wait()
    backups = world.rt.backups
    now = [backups.clock()]
    backups.clock = lambda: now[0]
    now[0] += timedelta(days=2, hours=23)
    assert backups.status()["warning"] is None
    now[0] += timedelta(hours=2)
    assert backups.status()["warning"] == "No backup has worked for more than 3 days."


def test_delete_all_backups_deletes_only_ours(world):
    world.enable()
    world.wait()
    world.rt.backups.make("Asha")
    notes = world.folder / "notes.txt"
    notes.write_text("mine")
    answer = world.client.delete("/api/backups").json()
    assert answer["deleted"] == 2 and answer["files"] == []
    assert [p.name for p in world.folder.iterdir()] == ["notes.txt"]
    assert world.client.get("/api/audit").json()[0]["action"] == "Delete backups"


def test_filevault_status_is_read_from_fdesetup(monkeypatch):
    import subprocess
    import sys

    monkeypatch.setattr(sys, "platform", "darwin")
    for out, expected in (
        ("FileVault is On.\n", "on"),
        ("FileVault is Off.\n", "off"),
        ("something else", "unknown"),
    ):
        monkeypatch.setattr(
            subprocess, "run", lambda *a, out=out, **k: subprocess.CompletedProcess(a, 0, out, "")
        )
        assert filevault_status() == expected

    def missing(*a, **k):
        raise FileNotFoundError("fdesetup")

    monkeypatch.setattr(subprocess, "run", missing)
    assert filevault_status() == "unknown"


def test_the_settings_page_choices_last_after_a_restart(world):
    assert world.rt.settings.matching.target_fpir == 0.001
    world.close()
    again = LocalClient(create_app(world.settings, warm_up=False))
    with again:
        assert again.app.state.runtime.settings.matching.target_fpir == 0.001
    world.client = LocalClient(create_app(world.settings, warm_up=False))
    world.client.__enter__()


# Restoring --------------------------------------------------------------------------------


def all_rows(path: Path) -> dict[str, list[tuple]]:
    with sqlite3.connect(path) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {
            n: conn.execute(f"SELECT * FROM {n} ORDER BY rowid").fetchall()  # noqa: S608
            for n in names
            if not n.startswith("sqlite_")
        }


def files_under(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in folder.rglob("*")
        if p.is_file() and p.name != "server.lock"
    }


def config_for(tmp_path: Path, settings) -> str:
    config = tmp_path / "restore.yaml"
    config.write_text(yaml.safe_dump({"paths": settings.paths.model_dump(mode="json")}))
    return str(config)


def made_backup(world) -> Path:
    world.enable()
    world.wait()
    [path] = world.rt.backups.files()
    return path


def test_a_full_backup_restored_into_another_folder_brings_everything_back(world):
    backup = made_backup(world)
    before_rows = all_rows(world.data / "spyder.db")
    before_files = {
        k: v
        for k, v in files_under(world.data).items()
        if k.split("/")[0] in ("subjects", "evidence")
        or k in ("camera-addresses.json", "settings.json")
    }
    backup_config = json.loads((world.data / "backup.json").read_text())
    calibration = world.calibration.read_bytes()
    old_data = str(world.data.resolve())
    world.close()

    elsewhere = settings_in(world.tmp / "new computer")  # another folder, nothing in it
    typed = f"{BACKUP_PW}\n"
    result = CliRunner().invoke(
        cli,
        ["backups", "restore", str(backup), "--config", config_for(world.tmp, elsewhere)],
        input=typed,
    )
    assert result.exit_code == 0, result.output
    assert BACKUP_PW not in result.output
    assert "photo paths were fixed" in result.output and "sign in again" in result.output
    new_data = elsewhere.paths.resolve(elsewhere.paths.data_dir).resolve()

    after_files = files_under(new_data)
    assert {k: v for k, v in after_files.items() if k not in ("spyder.db", "backup.json")} == (
        before_files
    )
    restored_config = json.loads(after_files["backup.json"])  # as it was when the backup began
    assert (restored_config["folder"], restored_config["keys"]) == (
        backup_config["folder"],
        backup_config["keys"],
    )
    assert elsewhere.paths.resolve(elsewhere.paths.calibration_file).read_bytes() == calibration
    assert stat.S_IMODE(new_data.stat().st_mode) == 0o700
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in new_data.rglob("*") if p.is_file())

    after_rows = all_rows(new_data / "spyder.db")
    moved = lambda v: v.replace(old_data, str(new_data)) if isinstance(v, str) else v  # noqa: E731
    for table, rows in before_rows.items():
        if table == "sessions":
            assert after_rows[table] == []  # everyone signs in again
        elif table == "audit":
            restored, added = after_rows[table][:-1], after_rows[table][-1]
            assert restored == rows[: len(restored)]
            # Only the line saying the backup was made is missing: it is written after the copy.
            assert [r[3] for r in rows[len(restored) :]] == ["Back up"]
            assert added[2:4] == ("(command line)", "Restore backup")
        else:
            assert after_rows[table] == [tuple(moved(v) for v in r) for r in rows], table
    with sqlite3.connect(new_data / "spyder.db") as conn:
        photos = json.loads(conn.execute("SELECT photos FROM subjects").fetchone()[0])
    assert photos == [str(new_data / "subjects" / "SUB-0001" / "ref_1.jpg")]

    # The restored folder starts as a working SightTrack, with the same settings.
    with LocalClient(create_app(elsewhere, warm_up=False)) as client:
        stranger = client.get("/api/subjects")
        assert stranger.status_code == 401  # old sessions are gone
        signed_in(client, "Asha", "owner")
        [person] = client.get("/api/subjects").json()
        assert person["name"] == "Bina Maharjan"
        assert client.get("/api/subjects/SUB-0001/photo").content == PHOTO
        assert client.get("/api/system").json()["target_fpir"] == 0.001
        assert client.app.state.runtime.addresses.get("CAM-01") == ADDRESS
    world.client = LocalClient(create_app(world.settings, warm_up=False))
    world.client.__enter__()


def test_restoring_over_the_same_folder_keeps_the_old_one_beside_it(world):
    backup = made_backup(world)
    world.rt.db.add_subject("SUB-0002", "Added after the backup", "Asha", 0.7, [])
    world.close()
    done = restore(world.settings, backup, BACKUP_PW)
    assert done.kept is not None and done.kept.parent == world.data.parent
    assert done.kept.name.startswith("data-before-restore-")
    names = [
        r[0] for r in sqlite3.connect(world.data / "spyder.db").execute("SELECT name FROM subjects")
    ]
    assert names == ["Bina Maharjan"]
    kept = [
        r[0] for r in sqlite3.connect(done.kept / "spyder.db").execute("SELECT name FROM subjects")
    ]
    assert "Added after the backup" in kept
    assert (done.kept / "recordings" / "lobby.mp4").read_bytes() == VIDEO  # videos stay there
    assert not done.moved
    world.client = LocalClient(create_app(world.settings, warm_up=False))
    world.client.__enter__()


def test_restore_refuses_while_sighttrack_is_running(world):
    backup = made_backup(world)
    with pytest.raises(BackupError, match="SightTrack is running"):
        restore(world.settings, backup, BACKUP_PW)
    assert SERVER_RUNNING.startswith("SightTrack is running")
    assert (world.data / "spyder.db").exists()


@pytest.mark.parametrize("problem", ["wrong password", "changed", "cut short"])
def test_a_bad_backup_or_password_changes_nothing(world, problem):
    backup = made_backup(world)
    world.close()
    before = files_under(world.data)
    blob = backup.read_bytes()
    password = BACKUP_PW
    if problem == "wrong password":
        password = "not the right one at all"
    elif problem == "changed":
        changed = bytearray(blob)
        changed[len(blob) // 2] ^= 0x40
        backup.write_bytes(bytes(changed))
    else:
        backup.write_bytes(blob[: len(blob) * 2 // 3])
    with pytest.raises(BackupError) as refused:
        restore(world.settings, backup, password)
    expected = {"wrong password": WRONG_PASSWORD, "changed": DAMAGED, "cut short": CUT_SHORT}[
        problem
    ]
    assert str(refused.value) == expected
    assert files_under(world.data) == before
    assert [p.name for p in world.data.parent.iterdir() if "restor" in p.name] == []
    world.client = LocalClient(create_app(world.settings, warm_up=False))
    world.client.__enter__()


def test_the_restore_command_says_a_wrong_password_plainly(world):
    backup = made_backup(world)
    world.close()
    result = CliRunner().invoke(
        cli,
        ["backups", "restore", str(backup), "--config", config_for(world.tmp, world.settings)],
        input="not the right one at all\n",
    )
    assert result.exit_code == 1
    assert "That password doesn’t open this backup. Nothing was changed." in result.output
    world.client = LocalClient(create_app(world.settings, warm_up=False))
    world.client.__enter__()


def test_restore_warns_when_git_could_commit_the_kept_folder(world):
    """The kept folder holds people's photos and camera addresses. The project's .gitignore
    covers it beside data/; a data folder under another name inside a Git folder isn't."""
    home = world.data.parent
    subprocess.run(["git", "init", "-q", str(home)], check=True)  # noqa: S607
    shutil.copy(PROJECT_ROOT / ".gitignore", home / ".gitignore")
    backup = made_backup(world)
    world.close()

    def restore_command():
        return CliRunner().invoke(
            cli,
            ["backups", "restore", str(backup), "--config", config_for(world.tmp, world.settings)],
            input=f"{BACKUP_PW}\n",
        )

    quiet = restore_command()
    assert quiet.exit_code == 0, quiet.output
    assert "Warning" not in quiet.output
    [kept] = home.glob("data-before-restore-*")
    untracked = subprocess.run(  # noqa: S607
        ["git", "-C", str(home), "status", "--porcelain", "--untracked-files=all"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    offered = [line[3:] for line in untracked.splitlines()]
    assert offered and not [f for f in offered if f.startswith(("data", ".data"))]

    other_name = home / "photos-before-restore-1"
    other_name.mkdir()
    assert unignored_in_git(other_name) == home
    assert unignored_in_git(world.folder) is None  # not inside a Git folder at all

    shutil.rmtree(kept)
    (home / ".gitignore").write_text("")  # as if the data folder had a name it doesn't cover
    warned = restore_command()
    assert warned.exit_code == 0, warned.output
    flat = "".join(warned.output.split())  # long paths are wrapped mid-name
    for words in (
        "Warning:",
        f"inside the Git folder {home}",
        "It holds private data",
        "don’t commit it",
    ):
        assert "".join(words.split()) in flat, words
    world.client = LocalClient(create_app(world.settings, warm_up=False))
    world.client.__enter__()


def test_a_backup_from_a_newer_version_is_refused(world, monkeypatch):
    world.enable()
    world.wait()
    monkeypatch.setattr(world.rt.backups, "_schema_version", SCHEMA_VERSION + 1)
    newer = world.rt.backups.make("Asha")
    with pytest.raises(BackupError, match="newer version of SightTrack"):
        check_backup(newer, BACKUP_PW)


def test_a_backup_with_a_path_outside_its_folders_is_refused(world, monkeypatch):
    world.enable()
    world.wait()

    def sneaky(self, tar):
        backups_module._add_bytes(tar, "data/../../outside.txt", b"escape")

    monkeypatch.setattr(backups_module.Backups, "_add_contents", sneaky)
    bad = world.rt.backups.make("Asha")
    with pytest.raises(BackupError, match="changed or damaged"):
        check_backup(bad, BACKUP_PW)


def test_no_plain_copy_of_the_data_is_ever_left_in_the_backup_folder(world):
    made_backup(world)
    world.rt.backups.make("Asha")
    for path in world.folder.iterdir():
        content = path.read_bytes()
        assert content.startswith(MAGIC)
        for secret in (PHOTO, SIGHTING, ADDRESS.encode(), b"SQLite format 3"):
            assert secret not in content
    assert sorted(os.listdir(world.folder)) == [p.name for p in world.rt.backups.files()]
