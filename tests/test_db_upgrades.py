"""Database upgrades: numbered steps from version 2, a copy first, all or nothing."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from spyderweb.cli import app
from spyderweb.config import StorageConfig
from spyderweb.storage import db as db_module
from spyderweb.storage.db import (
    BASE_SCHEMA,
    BASE_VERSION,
    SCHEMA_VERSION,
    UPGRADES,
    Database,
    NewerDatabaseError,
    SchemaError,
    upgrade_copy_path,
)
from spyderweb.storage.gc import GcReport, purge_upgrade_copies, run_gc

# The tables and rows as a version 2 SightTrack saved them, written with plain SQL.
V2_ROWS = {
    "subjects": [
        ("SUB-0001", "Bina Maharjan", "Bee", "Met at reception", '["visitor"]',
         "2026-10-01T09:00:00", "op.anna", 0.71, '["data/subjects/SUB-0001/ref_1.jpg"]'),
        ("SUB-0002", "Kofi Mensah", "", "", "[]",
         "2026-10-02T10:30:00", "op.ben", 0.42, '["data/subjects/SUB-0002/ref_1.jpg"]'),
    ],
    "templates": [
        ("SUB-0001", "arcface_r50", 1, 5, b"\x00\x01" * 8, "2026-10-01T09:00:01"),
        ("SUB-0002", "arcface_r50", 1, 5, b"\x02\x03" * 8, "2026-10-02T10:30:01"),
    ],
    "recordings": [
        ("REC-0001", "Corridor", "/videos/corridor.mp4", "CAM-01", 12.5, "2026-10-03T08:00:00"),
    ],
    "alerts": [
        ("ALT-0001", "SUB-0001", "CAM-01", "2026-10-04T11:00:00", "2026-10-04T11:00:05",
         0.81, 0.6, 14, 2.8, "confirmed", "2026-10-04T11:05:00", "data/evidence/ALT-0001"),
        ("ALT-0002", "SUB-0003", "CAM-02", "2026-10-05T12:00:00", "2026-10-05T12:00:02",
         0.55, 0.3, 4, 0.8, "unverified", None, "data/evidence/ALT-0002"),
    ],
}  # fmt: skip
V2_AUDIT = [
    ("2026-10-01T09:00:01", "op.anna", "Add subject", "SUB-0001", "Enrolled from 1 photo(s)"),
    ("2026-10-04T11:05:00", "op.anna", "Confirm", "SUB-0001", "ALT-0001 confirmed"),
]


def make_v2_database(path: Path) -> Path:
    conn = sqlite3.connect(path)
    for statement in BASE_SCHEMA:
        conn.execute(statement)
    for table, rows in V2_ROWS.items():
        marks = ", ".join("?" * len(rows[0]))
        conn.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)  # noqa: S608
    conn.executemany(
        "INSERT INTO audit (time, operator, action, subject, outcome) VALUES (?, ?, ?, ?, ?)",
        V2_AUDIT,
    )
    conn.execute(f"PRAGMA user_version = {BASE_VERSION}")
    conn.commit()
    conn.close()
    return path


def v2_contents(path: Path) -> dict[str, list[tuple]]:
    """Every version 2 column of every row, whatever version the file is now at."""
    conn = sqlite3.connect(path)
    contents = {}
    for table, rows in [*V2_ROWS.items(), ("audit", V2_AUDIT)]:
        columns = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]  # noqa: S608
        wanted = columns[: len(rows[0])] if table != "audit" else columns[1:6]
        contents[table] = conn.execute(
            f"SELECT {', '.join(wanted)} FROM {table} ORDER BY rowid"  # noqa: S608
        ).fetchall()
    conn.close()
    return contents


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dump(path: Path) -> list[str]:
    conn = sqlite3.connect(path)
    lines = [*conn.iterdump(), f"version {conn.execute('PRAGMA user_version').fetchone()[0]}"]
    conn.close()
    return lines


def version_of(path: Path) -> int:
    conn = sqlite3.connect(path)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    conn.close()
    return version


def copies(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.stem}-v*-copy-*{path.suffix}"))


def add_column(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE subjects ADD COLUMN extra TEXT NOT NULL DEFAULT ''")


def fail(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE subjects SET name = 'half-way'")
    raise RuntimeError("step went wrong")


# New and current databases -------------------------------------------------------------


def test_a_new_database_is_created_at_the_current_version_without_a_copy(tmp_path):
    path = tmp_path / "spyder.db"
    db = Database(path)
    assert db.upgrade_copy is None
    db.close()
    assert version_of(path) == SCHEMA_VERSION
    again = Database(path)  # opening a current database changes nothing
    assert again.upgrade_copy is None and copies(path) == []
    again.close()


def test_new_and_upgraded_databases_have_the_same_tables(tmp_path):
    new = Database(tmp_path / "new.db")
    new.close()
    old = make_v2_database(tmp_path / "old.db")
    Database(old).close()
    schema = (
        "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY 1, 2"
    )

    def tables(path):
        conn = sqlite3.connect(path)
        rows = conn.execute(schema).fetchall()
        conn.close()
        return [(kind, name, " ".join(sql.split())) for kind, name, sql in rows]

    assert tables(tmp_path / "new.db") == tables(old)


# Upgrading ------------------------------------------------------------------------------


def test_a_version_2_database_with_real_rows_is_upgraded_with_nothing_lost(tmp_path):
    path = make_v2_database(tmp_path / "spyder.db")
    before = v2_contents(path)

    db = Database(path, upgrades=[add_column])
    assert db.upgrade_copy is not None
    db.log("op.anna", "Sign in", "—", "after the upgrade")  # still works, triggers kept
    with pytest.raises(sqlite3.IntegrityError):
        db._conn.execute("DELETE FROM audit")
    db.close()

    assert version_of(path) == BASE_VERSION + 1
    after = v2_contents(path)
    assert after["audit"][:-1] == before["audit"]  # plus the entry written above
    assert {k: v for k, v in after.items() if k != "audit"} == {
        k: v for k, v in before.items() if k != "audit"
    }
    copy = copies(path)
    assert copy == [db.upgrade_copy]
    assert copy[0].name.startswith(f"spyder-v{BASE_VERSION}-copy-")
    assert version_of(copy[0]) == BASE_VERSION and v2_contents(copy[0]) == before


def test_the_real_upgrade_steps_keep_every_row(tmp_path):
    path = make_v2_database(tmp_path / "spyder.db")
    before = v2_contents(path)
    db = Database(path)
    assert (db.upgrade_copy is not None) == (len(UPGRADES) > 0)
    db.close()
    assert version_of(path) == SCHEMA_VERSION
    assert v2_contents(path) == before


def test_an_upgrade_that_fails_half_way_changes_nothing(tmp_path):
    path = make_v2_database(tmp_path / "spyder.db")
    before = dump(path)

    with pytest.raises(SchemaError) as error:
        Database(path, upgrades=[add_column, fail])
    assert "Nothing was changed" in str(error.value)
    assert dump(path) == before  # no new column, no renamed people, still version 2
    assert len(copies(path)) == 1  # the copy taken first is kept, and named in the message
    assert str(copies(path)[0]) in str(error.value)


def test_no_upgrade_when_the_copy_cannot_be_made(tmp_path, monkeypatch):
    path = make_v2_database(tmp_path / "spyder.db")
    before = dump(path)

    def no_space(*args):
        raise OSError("No space left on device")

    monkeypatch.setattr(db_module, "_copy", no_space)
    with pytest.raises(SchemaError) as error:
        Database(path, upgrades=[add_column])
    assert "couldn't make a safety copy" in str(error.value)
    assert dump(path) == before and copies(path) == []


def test_two_programs_starting_together_upgrade_once(tmp_path):
    path = make_v2_database(tmp_path / "spyder.db")
    runs = []

    def slow_step(conn):
        runs.append(threading.get_ident())
        time.sleep(0.3)
        add_column(conn)

    results: list[object] = []

    def open_it():
        try:
            db = Database(path, upgrades=[slow_step])
            results.append(db.upgrade_copy)
            db.close()
        except Exception as error:  # noqa: BLE001 — reported by the assertion below
            results.append(error)

    threads = [threading.Thread(target=open_it) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not any(isinstance(r, Exception) for r in results), results
    assert len(runs) == 1 and len(copies(path)) == 1
    assert version_of(path) == BASE_VERSION + 1


# Refusals -------------------------------------------------------------------------------


def test_a_database_from_a_newer_version_is_refused_and_left_alone(tmp_path):
    path = make_v2_database(tmp_path / "spyder.db")
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 3}")
    conn.commit()
    conn.close()
    before = digest(path)

    with pytest.raises(NewerDatabaseError) as error:
        Database(path)
    assert "newer version of SightTrack" in str(error.value)
    assert digest(path) == before and copies(path) == []


@pytest.mark.parametrize("version", [0, 1])
def test_an_unknown_database_with_tables_is_refused(tmp_path, version):
    path = tmp_path / "other.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE subjects (id TEXT)")
    conn.execute(f"PRAGMA user_version = {version}")
    conn.commit()
    conn.close()
    before = digest(path)
    with pytest.raises(SchemaError) as error:
        Database(path)
    assert "Nothing was changed" in str(error.value)
    assert digest(path) == before and copies(path) == []


def test_serve_prints_one_plain_message_for_a_newer_database(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    path = make_v2_database(data / "spyder.db")
    conn = sqlite3.connect(path)
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    conn.commit()
    conn.close()
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump(
            {"paths": {"data_dir": str(data), "database": str(path)}, "api": {"port": 1}}
        )
    )

    result = CliRunner().invoke(app, ["serve", "--config", str(config)])
    assert result.exit_code == 1
    assert "newer version of SightTrack" in result.output
    assert "Traceback" not in result.output
    assert result.exception is None or isinstance(result.exception, SystemExit)


# Clean-up of the copies -----------------------------------------------------------------


def test_copies_are_deleted_after_the_retention_period(tmp_path):
    database = tmp_path / "spyder.db"
    old = upgrade_copy_path(database, 2, datetime.now() - timedelta(days=31))
    recent = upgrade_copy_path(database, 2, datetime.now() - timedelta(days=29))
    unrelated = tmp_path / "spyder-v2-copy-notadate.db"
    for path in (old, recent, unrelated):
        path.write_bytes(b"copy")

    report = GcReport()
    purge_upgrade_copies(database, 30, report)
    assert not old.exists() and recent.exists() and unrelated.exists()
    assert report.upgrade_copies == 1 and "1 database copy" in report.summary()


def test_the_normal_clean_up_deletes_old_copies(tmp_path):
    db = Database(tmp_path / "spyder.db")
    old = upgrade_copy_path(db.path, 2, datetime.now() - timedelta(days=40))
    old.write_bytes(b"copy")
    report = run_gc(db, tmp_path, tmp_path / "cache", StorageConfig())
    assert not old.exists() and report.upgrade_copies == 1
    db.close()
