from pathlib import Path

import pytest
from pydantic import ValidationError

from spyderweb.config import load_settings


def test_default_config_loads():
    settings = load_settings()
    assert settings.recognition.model == "arcface_r50"
    assert 0 < settings.matching.target_fpir < 1


def test_override_merges_nested_values(tmp_path: Path):
    override = tmp_path / "override.yaml"
    override.write_text("matching:\n  target_fpir: 0.001\n")

    settings = load_settings(override)

    assert settings.matching.target_fpir == 0.001
    assert settings.matching.top_r == 20  # untouched default survives the merge


def test_unknown_key_is_rejected(tmp_path: Path):
    override = tmp_path / "typo.yaml"
    override.write_text("matching:\n  treshold: 0.4\n")

    with pytest.raises(ValidationError):
        load_settings(override)


def test_config_file_from_environment(tmp_path: Path, monkeypatch):
    override = tmp_path / "env.yaml"
    override.write_text("matching:\n  top_r: 7\n")
    monkeypatch.setenv("SPYDER_CONFIG", str(override))
    assert load_settings().matching.top_r == 7
