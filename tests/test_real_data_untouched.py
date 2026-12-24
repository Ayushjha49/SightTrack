"""Tests never use the real data folder: each has its own, and touching the real one fails.

The guard is in conftest.py. These tests check that it is on and that it catches what it
should, by raising the same audit events Python raises for a real file, without opening
anything in the real folder.
"""

import sys

import conftest
from spyderweb.config import PROJECT_ROOT, Settings, load_settings
from spyderweb.storage.saved_settings import saved_settings_path

REAL = PROJECT_ROOT / "data"


def caught(event: str, *args) -> list[tuple[str, str]]:
    """What the guard records for one event, taken back out so this test still passes."""
    before = len(conftest.touched)
    sys.audit(event, *args)  # only the event: nothing is opened or changed
    found = conftest.touched[before:]
    del conftest.touched[before:]
    return found


def test_every_test_has_its_own_data_folder(own_data_folder):
    settings = load_settings()
    paths = settings.paths
    for name in ("data_dir", "database", "index_cache_dir", "calibration_file", "gallery_dir"):
        resolved = paths.resolve(getattr(paths, name))
        assert resolved.is_relative_to(own_data_folder), name
        assert not resolved.is_relative_to(REAL), name
    assert saved_settings_path(settings).is_relative_to(own_data_folder)
    assert paths.resolve(paths.models_dir) == PROJECT_ROOT / "models"  # models are shared


def test_an_explicit_config_file_still_uses_the_test_folder(tmp_path, own_data_folder):
    override = tmp_path / "override.yaml"
    override.write_text("matching:\n  top_r: 5\n")
    settings = load_settings(override)
    assert settings.matching.top_r == 5
    assert settings.paths.resolve(settings.paths.data_dir) == own_data_folder


def test_settings_built_in_a_test_use_the_test_folder_too(tmp_path, own_data_folder):
    # Settings made by hand keep the built-in defaults for what they leave out.
    settings = Settings.model_validate({"paths": {"data_dir": str(tmp_path)}})
    cache = settings.paths.resolve(settings.paths.index_cache_dir)
    assert cache == own_data_folder / "cache" / "indexes"
    assert settings.paths.resolve(settings.paths.data_dir) == tmp_path


def test_reading_or_writing_the_real_data_folder_is_caught():
    assert caught("open", str(REAL / "settings.json"), "r", 0)
    assert caught("open", (REAL / "spyder.db").as_posix().encode(), "rb", 0)
    assert caught("sqlite3.connect", REAL / "spyder.db")
    assert caught("os.listdir", str(REAL))
    assert caught("os.mkdir", str(REAL / "evidence" / "ALT-0001"), 0o700, None)
    assert caught("os.rename", "/elsewhere/a.jpg", str(REAL / "a.jpg"), None, None)
    assert caught("shutil.rmtree", str(REAL / "cache"), None)


def test_other_folders_are_not_caught(tmp_path):
    assert not caught("open", str(tmp_path / "settings.json"), "r", 0)
    assert not caught("open", str(PROJECT_ROOT / "configs" / "default.yaml"), "r", 0)
    assert not caught("open", str(PROJECT_ROOT / "data-other" / "x"), "r", 0)  # not data/
    assert not caught("open", 3, "r", 0)  # an open file, by number
    assert not caught("os.listdir", str(PROJECT_ROOT / "models"))
