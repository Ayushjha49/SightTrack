"""Every test gets its own data folder, and none may read or write the real one.

Every path in the data folder (`data/...` in configs/default.yaml and in the built-in
defaults) is a relative path that the settings resolve from the project. During tests a
relative `data/...` path leads to the test's own temporary folder instead, a new one for each
test, and `configs/local.yaml` is never read. Programs a test starts get the same folder
through $SPYDER_CONFIG. Models, configs and eval files are still read from the project.

A guard watches every file the tests open, list, create, move or delete, and every
database they connect to. A test that touches the real data folder fails, and so does the
run if anything outside a test does.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

import spyderweb.config as settings_module

REAL_DATA = os.path.realpath(settings_module.PROJECT_ROOT / "data")
_DATA_PATHS = {  # every setting in the data folder, for programs a test starts
    "data_dir": "",
    "database": "spyder.db",
    "index_cache_dir": "cache/indexes",
    "calibration_file": "calibration.json",
    "gallery_dir": "gallery",
    "distractors_dir": "distractors",
    "tinyface_dir": "benchmarks/tinyface",
}

# Audit events that read or change files, and which arguments are paths.
_PATH_ARGS = {
    "open": (0,),
    "os.listdir": (0,),
    "os.scandir": (0,),
    "os.mkdir": (0,),
    "os.rmdir": (0,),
    "os.remove": (0,),
    "os.rename": (0, 1),
    "os.replace": (0, 1),
    "os.link": (0, 1),
    "os.symlink": (0, 1),
    "os.chmod": (0,),
    "os.chown": (0,),
    "os.utime": (0,),
    "os.truncate": (0,),
    "shutil.copyfile": (0, 1),
    "shutil.copytree": (0, 1),
    "shutil.move": (0, 1),
    "shutil.rmtree": (0,),
    "glob.glob": (0,),
    "sqlite3.connect": (0,),
}

touched: list[tuple[str, str]] = []  # (event, path) while the current test runs
outside: list[tuple[str, str]] = []  # (event, path) outside any test
_in_test = False
_checking = False


def touches_real_data(event: str, args: tuple) -> str | None:
    """The path in the real data folder that this event reads or changes, if any."""
    for i in _PATH_ARGS.get(event, ()):
        if i >= len(args) or isinstance(args[i], int) or args[i] is None:
            continue
        try:
            path = os.path.realpath(os.fsdecode(args[i]))
        except (TypeError, ValueError):
            continue
        if path == REAL_DATA or path.startswith(REAL_DATA + os.sep):
            return path
    return None


def _guard(event: str, args: tuple) -> None:
    global _checking
    if _checking or event not in _PATH_ARGS:
        return
    _checking = True  # realpath may cause events of its own
    try:
        path = touches_real_data(event, args)
        if path is not None:
            (touched if _in_test else outside).append((event, path))
    finally:
        _checking = False


_data_folder = Path(tempfile.mkdtemp(prefix="sighttrack-tests-")) / "data"  # until a test starts
_resolve_from_project = settings_module.PathsConfig.resolve


def _resolve_in_test_folder(self, path: Path) -> Path:
    if not path.is_absolute() and path.parts[:1] == ("data",):
        return _data_folder.joinpath(*path.parts[1:])
    return _resolve_from_project(self, path)


def paths_file(home: Path) -> Path:
    """A $SPYDER_CONFIG file that puts the data folder in `home`, for programs a test starts."""
    data = home / "data"
    paths = {key: str(data / rel) if rel else str(data) for key, rel in _DATA_PATHS.items()}
    env = home / "paths.yaml"
    env.write_text(yaml.safe_dump({"paths": paths}))
    return env


def pytest_configure(config: pytest.Config) -> None:
    # Before any test is collected: the test folder for every relative data path, then the guard.
    settings_module.PathsConfig.resolve = _resolve_in_test_folder
    settings_module.LOCAL_CONFIG = _data_folder.parent / "local.yaml"  # never there
    os.environ[settings_module.CONFIG_ENV] = str(paths_file(_data_folder.parent))
    sys.addaudithook(_guard)


@pytest.fixture(autouse=True)
def own_data_folder(tmp_path_factory, monkeypatch):
    """A new data folder for each test, and the test fails if it touched the real one."""
    global _data_folder, _in_test
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv(settings_module.CONFIG_ENV, str(paths_file(home)))
    session_folder, _data_folder = _data_folder, home / "data"
    touched.clear()
    _in_test = True
    try:
        yield _data_folder
    finally:
        _in_test = False
        _data_folder = session_folder
    if touched:
        found = "\n".join(f"  {event}: {path}" for event, path in dict.fromkeys(touched))
        touched.clear()
        pytest.fail(f"This test read or changed the real data folder {REAL_DATA}:\n{found}")


def pytest_sessionfinish(session: pytest.Session) -> None:
    if outside:  # outside any test: collection, or a fixture shared by several tests
        found = "\n".join(f"  {event}: {path}" for event, path in dict.fromkeys(outside))
        print(f"\nThe real data folder {REAL_DATA} was read or changed:\n{found}")
        session.exitstatus = 1
