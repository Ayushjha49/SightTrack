"""The data folder is 0700 and every file in it 0600, from the moment it is made; files saved
before are fixed at start-up. `serve` listens only on this computer."""

from __future__ import annotations

import io
import os
import stat
from pathlib import Path

import cv2
import numpy as np
import pytest
import yaml
from fastapi import UploadFile
from typer.testing import CliRunner

from spyderweb.api.deps import save_upload
from spyderweb.api.runtime import Runtime
from spyderweb.cli import app as cli
from spyderweb.storage.db import UPGRADES, Database, store_reference_photos
from spyderweb.watch.evidence import save_evidence
from test_api import settings_in


@pytest.fixture(autouse=True)
def open_umask():
    """Start each test as a careless process would (022), and put the umask back after."""
    before = os.umask(0o022)
    yield
    os.umask(before)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def modes_under(*folders: Path) -> dict[str, int]:
    found = {}
    for folder in folders:
        found[str(folder)] = mode(folder)
        for root, dirs, files in os.walk(folder):
            for name in dirs + files:
                found[str(Path(root) / name)] = mode(Path(root) / name)
    return found


def assert_private(*folders: Path) -> None:
    for path, m in modes_under(*folders).items():
        expected = 0o700 if Path(path).is_dir() else 0o600
        assert m == expected, f"{path} is {oct(m)}"


def image(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.full((40, 40, 3), 120, np.uint8))
    return path


def test_data_saved_before_is_made_private_at_start_up(tmp_path):
    settings = settings_in(tmp_path)
    data, cache = tmp_path / "data", tmp_path / "cache"
    Database(data / "spyder.db").close()  # made with umask 022: readable by everyone
    image(data / "subjects" / "SUB-0001" / "ref_1.jpg")
    image(data / "evidence" / "ALT-0001" / "face.jpg")
    (data / "recordings").mkdir()
    (data / "recordings" / "lobby.mp4").write_bytes(b"video")
    (data / "camera-addresses.json").write_text("{}")
    (cache / "abc_arcface").mkdir(parents=True)
    (cache / "abc_arcface" / "index.faiss").write_bytes(b"index")
    assert mode(data / "spyder.db") == 0o644 and mode(data / "subjects") == 0o755

    rt = Runtime(settings)
    try:
        assert_private(data, cache)
    finally:
        rt.shutdown()
        rt.db.close()


def test_new_files_are_private_from_the_moment_they_are_made(tmp_path):
    settings = settings_in(tmp_path)
    data, cache = tmp_path / "data", tmp_path / "cache"
    rt = Runtime(settings)  # from here on the process makes private files
    try:
        photo = image(tmp_path / "upload" / "bina.jpg")
        store_reference_photos(data, "SUB-0001", [photo])
        frame = np.zeros((60, 60, 3), np.uint8)
        save_evidence(data / "evidence", "ALT-0001", frame, (5, 5, 30, 30))
        save_upload(UploadFile(io.BytesIO(b"video"), filename="lobby.mp4"), {".mp4"},
                    data / "recordings")  # fmt: skip
        (cache / "abc_arcface").mkdir(parents=True)
        (cache / "abc_arcface" / "index.faiss").write_bytes(b"index")
        rt.addresses.set("CAM-01", "rtsp://10.0.0.5/live")
        rt.db.log("asha", "Sign in", "—", "")
        assert_private(data, cache)
    finally:
        rt.shutdown()
        rt.db.close()


def test_the_copy_made_before_an_upgrade_is_private(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    Database(data / "spyder.db", upgrades=UPGRADES[:2]).close()  # an older version
    config = tmp_path / "config.yaml"
    paths = settings_in(tmp_path).paths.model_dump(mode="json")
    config.write_text(yaml.safe_dump({"paths": paths}))
    result = CliRunner().invoke(cli, ["log", "--config", str(config)])
    assert result.exit_code == 0, result.output
    copies = list(data.glob("spyder-v4-copy-*.db"))
    assert copies and all(mode(c) == 0o600 for c in copies)
    assert_private(data)


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.20", "::", "sighttrack.local"])
def test_serve_refuses_any_address_but_this_computer(tmp_path, host, monkeypatch):
    started = []
    monkeypatch.setattr("uvicorn.Server.run", lambda self, *a, **k: started.append(self))
    config = tmp_path / "config.yaml"
    settings = settings_in(tmp_path).model_dump(mode="json")
    config.write_text(yaml.safe_dump({"paths": settings["paths"], "api": {"host": host}}))
    result = CliRunner().invoke(cli, ["serve", "--config", str(config)])
    assert result.exit_code == 2
    text = " ".join(result.output.split())
    assert "only be opened on this computer" in text and "isn't supported yet" in text
    assert started == []
    assert not (tmp_path / "data" / "spyder.db").exists()  # refused before anything was made


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_serve_starts_on_this_computer(tmp_path, host, monkeypatch):
    started = []
    monkeypatch.setattr("uvicorn.Server.run", lambda self, *a, **k: started.append(self))
    config = tmp_path / "config.yaml"
    settings = settings_in(tmp_path).model_dump(mode="json")
    config.write_text(yaml.safe_dump({"paths": settings["paths"], "api": {"host": host}}))
    result = CliRunner().invoke(cli, ["serve", "--config", str(config)])
    assert result.exit_code == 0, result.output
    assert len(started) == 1 and started[0].config.host == host
