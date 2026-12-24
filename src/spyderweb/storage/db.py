"""SQLite persistence: subjects, per-model face templates, recordings, cameras, live alerts
and the append-only audit log."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from spyderweb.accounts import (
    SESSION_IDLE_S,
    SESSION_MAX_S,
    SESSION_TOUCH_S,
    Account,
    AccountError,
    name_key,
    wait_after,
)
from spyderweb.types import Template
from spyderweb.watch.alerts import LiveAlert

# The tables as they were at version 2, the oldest version that can be upgraded. A new
# database starts from these and runs every upgrade step, so new and upgraded databases
# always end up the same. Each statement runs on its own (no executescript(), which commits).
BASE_VERSION = 2
BASE_SCHEMA = [
    """
    CREATE TABLE subjects (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        alias       TEXT NOT NULL DEFAULT '',
        notes       TEXT NOT NULL DEFAULT '',
        tags        TEXT NOT NULL DEFAULT '[]',
        created_at  TEXT NOT NULL,
        created_by  TEXT NOT NULL,
        quality     REAL NOT NULL,
        photos      TEXT NOT NULL DEFAULT '[]'
    )
    """,
    """
    CREATE TABLE templates (
        subject_id  TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
        model       TEXT NOT NULL,
        n_photos    INTEGER NOT NULL,
        k_views     INTEGER NOT NULL,
        vector      BLOB NOT NULL,
        created_at  TEXT NOT NULL,
        PRIMARY KEY (subject_id, model)
    )
    """,
    """
    CREATE TABLE recordings (
        id          TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        path        TEXT NOT NULL UNIQUE,
        camera      TEXT NOT NULL DEFAULT '',
        duration_s  REAL NOT NULL,
        added_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE alerts (
        id            TEXT PRIMARY KEY,
        subject_id    TEXT NOT NULL,
        source_id     TEXT NOT NULL,
        raised_at     TEXT NOT NULL,
        updated_at    TEXT NOT NULL,
        best_score    REAL NOT NULL,
        best_quality  REAL NOT NULL,
        frames_seen   INTEGER NOT NULL,
        in_view_s     REAL NOT NULL,
        status        TEXT NOT NULL DEFAULT 'unverified',
        resolved_at   TEXT,
        evidence_dir  TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE audit (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        time      TEXT NOT NULL,
        operator  TEXT NOT NULL,
        action    TEXT NOT NULL,
        subject   TEXT NOT NULL,
        outcome   TEXT NOT NULL
    )
    """,
    """
    CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END
    """,
    """
    CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit
    BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END
    """,
]

UpgradeStep = Callable[[sqlite3.Connection], None]


def _to_v3_consent(conn: sqlite3.Connection) -> None:
    """Who recorded a person's consent, and when. Empty for people saved before this."""
    conn.execute("ALTER TABLE subjects ADD COLUMN consent_by TEXT")
    conn.execute("ALTER TABLE subjects ADD COLUMN consent_at TEXT")


def _to_v4_cameras(conn: sqlite3.Connection) -> None:
    """Cameras are remembered across restarts. Never their address or login: those live in a
    separate file. A removed camera keeps its row (removed_at set), so its name stays with
    its old sightings and its number is never given out again."""
    conn.execute(
        """
        CREATE TABLE cameras (
            id            TEXT PRIMARY KEY,
            name          TEXT NOT NULL,
            kind          TEXT NOT NULL,
            device        TEXT,
            device_name   TEXT,
            mirror        INTEGER NOT NULL DEFAULT 0,
            rotate180     INTEGER NOT NULL DEFAULT 0,
            stopped       INTEGER NOT NULL DEFAULT 0,
            added_by      TEXT NOT NULL,
            added_at      TEXT NOT NULL,
            offline_since TEXT,
            removed_at    TEXT
        )
        """
    )


def _to_v5_answers(conn: sqlite3.Connection) -> None:
    """Answers can be undone. Who answered (empty for older answers: not recorded), a counter
    that grows with every change to the answer (so a change made by someone else in the
    meantime is noticed), and when the clean-up deleted the photos."""
    conn.execute("ALTER TABLE alerts ADD COLUMN answered_by TEXT")
    conn.execute("ALTER TABLE alerts ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
    conn.execute("ALTER TABLE alerts ADD COLUMN photos_deleted_at TEXT")


def _to_v6_sighting_lookups(conn: sqlite3.Connection) -> None:
    """Indexes, so finding a person's sightings stays quick with thousands of them."""
    conn.execute("CREATE INDEX alerts_by_subject ON alerts (subject_id, raised_at)")
    conn.execute("CREATE INDEX alerts_by_time ON alerts (raised_at)")


def _to_v7_photos(conn: sqlite3.Connection) -> None:
    """A person can have several photos. Each photo gets a fixed id that is never given out
    again (AUTOINCREMENT), and one is the main photo. Photos of people saved before are
    copied in, the first one as the main photo. The old `subjects.photos` list is no longer
    read; it is left as it was."""
    conn.execute(
        """
        CREATE TABLE subject_photos (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            subject_id  TEXT NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
            path        TEXT NOT NULL,
            main        INTEGER NOT NULL DEFAULT 0,
            added_at    TEXT NOT NULL,
            added_by    TEXT NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX subject_photos_by_subject ON subject_photos (subject_id)")
    people = conn.execute("SELECT id, photos, created_at, created_by FROM subjects ORDER BY rowid")
    for person in people.fetchall():
        for i, path in enumerate(json.loads(person[1])):
            conn.execute(
                "INSERT INTO subject_photos (subject_id, path, main, added_at, added_by)"
                " VALUES (?, ?, ?, ?, ?)",
                (person[0], path, int(i == 0), person[2], person[3]),
            )


def _to_v8_alert_hours(conn: sqlite3.Connection) -> None:
    """Alert hours for each camera (empty: always), and whether a sighting was first made
    outside them (then it was saved quietly: no sound, notification or "New sighting" bar).
    Sightings saved before this were not quiet."""
    conn.execute("ALTER TABLE cameras ADD COLUMN alert_hours TEXT")
    conn.execute("ALTER TABLE alerts ADD COLUMN quiet INTEGER NOT NULL DEFAULT 0")


def _to_v9_accounts(conn: sqlite3.Connection) -> None:
    """Accounts with a password (only its salted scrypt hash) and a role, sessions (only a
    hash of each token), and how long a name must wait after wrong passwords. Log entries
    keep the names they were written with, so they don't point at accounts."""
    conn.execute(
        """
        CREATE TABLE accounts (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            name                 TEXT NOT NULL,
            name_key             TEXT NOT NULL UNIQUE,
            password_hash        TEXT NOT NULL,
            role                 TEXT NOT NULL CHECK (role IN ('owner', 'staff')),
            created_at           TEXT NOT NULL,
            created_by           TEXT NOT NULL,
            password_changed_at  TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE sessions (
            token_hash    TEXT PRIMARY KEY,
            account_id    INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            started_at    REAL NOT NULL,
            last_used_at  REAL NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX sessions_by_account ON sessions (account_id)")
    conn.execute(
        """
        CREATE TABLE sign_in_waits (
            name_key    TEXT PRIMARY KEY,
            failures    INTEGER NOT NULL,
            wait_until  REAL NOT NULL
        )
        """
    )


def _to_v10_keep_watching(conn: sqlite3.Connection) -> None:
    """Whether a camera keeps watching when SightTrack is closed (nobody has a signed-in page
    open), and starts by itself with SightTrack. Off for this computer's cameras: they start
    only when an owner turns them on. On for network cameras, as before."""
    conn.execute("ALTER TABLE cameras ADD COLUMN keep_watching INTEGER NOT NULL DEFAULT 1")
    conn.execute("UPDATE cameras SET keep_watching = 0 WHERE kind = 'live'")


def _to_v11_discard_and_keeping(conn: sqlite3.Connection) -> None:
    """Sightings can be discarded (the row goes too), so the last sighting number given out is
    kept on its own and never given out again. Pictures of a sighting nobody answered are kept
    for a set time from `kept_from`; for sightings saved before this, that time starts now.
    `delete_warned_at` is when the app started saying the pictures will be deleted: they are
    never deleted before that has been shown for the warning period."""
    conn.execute("CREATE TABLE numbers (name TEXT PRIMARY KEY, last INTEGER NOT NULL)")
    conn.execute(
        "INSERT INTO numbers (name, last) SELECT 'alert',"
        " COALESCE(MAX(CAST(SUBSTR(id, 5) AS INTEGER)), 0) FROM alerts"
    )
    conn.execute("ALTER TABLE alerts ADD COLUMN kept_from TEXT")
    conn.execute("UPDATE alerts SET kept_from = ?", (_now(),))
    conn.execute("ALTER TABLE alerts ADD COLUMN delete_warned_at TEXT")


# UPGRADES[i] takes a database from version BASE_VERSION + i to BASE_VERSION + i + 1. A step
# runs inside the upgrade's transaction: it must not commit, and must not use executescript().
UPGRADES: list[UpgradeStep] = [
    _to_v3_consent,
    _to_v4_cameras,
    _to_v5_answers,
    _to_v6_sighting_lookups,
    _to_v7_photos,
    _to_v8_alert_hours,
    _to_v9_accounts,
    _to_v10_keep_watching,
    _to_v11_discard_and_keeping,
]

SCHEMA_VERSION = BASE_VERSION + len(UPGRADES)

UPGRADE_COPY_PATTERN = "{stem}-v*-copy-*{suffix}"

RESOLVED_STATUSES = ("confirmed", "rejected")
# "unanswered": nobody answered it in time, so its pictures were deleted (it left To check).
ALERT_STATUSES = ("unverified", "escalated", *RESOLVED_STATUSES, "unanswered")
PENDING_STATUSES = ("unverified", "escalated")


class AnswerConflictError(RuntimeError):
    """Someone changed the answer since the person looked at it. Nothing was changed."""


class PhotosGoneError(RuntimeError):
    """The clean-up has deleted the sighting's photos, so its answer stays as it is."""


@dataclass(frozen=True)
class SubjectPhoto:
    id: int  # fixed, never given out again
    subject_id: str
    path: str
    main: bool
    added_at: str
    added_by: str


@dataclass(frozen=True)
class Subject:
    id: str
    name: str
    alias: str
    notes: str
    tags: list[str]
    created_at: str
    created_by: str
    quality: float
    photos: list[str]  # stored reference photo paths, the main photo first
    consent_by: str | None = None  # who recorded the person's consent (None: not recorded)
    consent_at: str | None = None  # when, by the server's clock
    photo_list: list[SubjectPhoto] = field(default_factory=list)  # same order as `photos`


@dataclass(frozen=True)
class Camera:
    """A saved camera. `device` is a computer camera's number; never an address."""

    id: str
    name: str
    kind: str  # live | network | replay
    device: str | None
    device_name: str | None
    mirror: bool
    rotate180: bool
    stopped: bool
    added_by: str
    added_at: str
    offline_since: str | None
    removed_at: str | None
    alert_hours: str | None = None  # JSON, see watch/hours.py; None: always
    # Keeps watching when SightTrack is closed, and starts with it (this computer's: no).
    keep_watching: bool = True


CAMERA_FIELDS = (
    "name", "mirror", "rotate180", "stopped", "offline_since", "alert_hours", "keep_watching",
)  # fmt: skip


@dataclass(frozen=True)
class Recording:
    id: str
    name: str
    path: str
    camera: str
    duration_s: float
    added_at: str


@dataclass(frozen=True)
class StoredAlert:
    id: str
    subject_id: str
    source_id: str
    raised_at: str
    updated_at: str
    best_score: float
    best_quality: float
    frames_seen: int
    in_view_s: float
    status: str
    resolved_at: str | None
    evidence_dir: str
    answered_by: str | None = None
    revision: int = 0
    photos_deleted_at: str | None = None
    quiet: bool = False  # first made outside the camera's alert hours
    kept_from: str | None = None  # when the time for answering it started
    delete_warned_at: str | None = None  # when "its pictures will be deleted" was first shown


@dataclass(frozen=True)
class AuditEntry:
    time: str
    operator: str
    action: str
    subject: str
    outcome: str


SUBJECT_FIELDS = ("name", "alias", "notes", "tags")  # what can be edited after adding


class SchemaError(RuntimeError):
    """The database can't be opened or upgraded. The message is meant for people."""


class LastPhotoError(ValueError):
    """A person always keeps at least one photo."""


class NewerDatabaseError(SchemaError):
    """The database was written by a newer SightTrack."""


def upgrade_copy_path(path: Path, version: int, when: datetime) -> Path:
    """Where the copy taken before an upgrade goes: next to the database."""
    return path.with_name(f"{path.stem}-v{version}-copy-{when:%Y%m%d-%H%M%S}{path.suffix}")


def _user_tables(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
    ).fetchone()[0]


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _copy(path: Path, version: int) -> Path:
    """Copy the database with SQLite's backup function, and check the copy can be read."""
    target = upgrade_copy_path(path, version, datetime.now())
    source = sqlite3.connect(path)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
        ok = copy.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        if not ok or _version(copy) != version:
            raise sqlite3.DatabaseError("the copy did not check out")
    except BaseException:
        copy.close()
        target.unlink(missing_ok=True)
        raise
    finally:
        source.close()
    copy.close()
    return target


def prepare_schema(
    conn: sqlite3.Connection, path: Path, upgrades: list[UpgradeStep] | None = None
) -> Path | None:
    """Create a new database, or upgrade an older one, to the current version.

    An upgrade first copies the database next to it, then runs every step and the new
    version number in one transaction: if anything fails, nothing is changed. The write
    lock is taken before the version is read again, so two programs starting together
    don't both upgrade. Returns the copy taken before an upgrade, if any.
    """
    steps = UPGRADES if upgrades is None else upgrades
    target = BASE_VERSION + len(steps)
    if _version(conn) == target and _user_tables(conn):
        return None  # the usual case: nothing to do, no lock needed

    previous_isolation = conn.isolation_level
    conn.isolation_level = None  # this function issues BEGIN and COMMIT itself
    copy = None
    try:
        conn.execute("BEGIN IMMEDIATE")  # the write lock: other programs wait here
        try:
            version, tables = _version(conn), _user_tables(conn)
            if version == target and tables:
                conn.execute("COMMIT")  # another program finished the upgrade meanwhile
                return None
            if version > target:
                raise NewerDatabaseError(
                    f"This database was saved by a newer version of SightTrack (database "
                    f"version {version}; this version can open up to {target}). Install the "
                    f"newer SightTrack to use it. Nothing was changed. ({path})"
                )
            if tables and version < BASE_VERSION:
                raise SchemaError(
                    f"This SightTrack can't open {path}: it is not a database it knows how "
                    f"to upgrade (database version {version}). Nothing was changed."
                )
            if tables:
                try:
                    copy = _copy(path, version)
                except (sqlite3.Error, OSError) as error:
                    raise SchemaError(
                        f"SightTrack needs to update the database {path}, but couldn't make "
                        f"a safety copy first ({error}), so it didn't update it. Nothing "
                        "was changed. Check there is free space next to the database."
                    ) from error
                first = version - BASE_VERSION
            else:  # a new, empty database
                for statement in BASE_SCHEMA:
                    conn.execute(statement)
                first = 0
            for step in steps[first:]:
                step(conn)
            conn.execute(f"PRAGMA user_version = {target}")
            conn.execute("COMMIT")
        except BaseException as error:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if isinstance(error, SchemaError) or not copy:
                raise
            raise SchemaError(
                f"Updating the database {path} failed ({error}). Nothing was changed, so "
                f"this database still works with the previous SightTrack. A copy taken "
                f"before the update is at {copy}."
            ) from error
    finally:
        conn.isolation_level = previous_isolation
    return copy


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _next_id(conn: sqlite3.Connection, table: str, prefix: str) -> str:
    row = conn.execute(
        f"SELECT MAX(CAST(SUBSTR(id, {len(prefix) + 1}) AS INTEGER)) FROM {table}"  # noqa: S608
    ).fetchone()
    return f"{prefix}{(row[0] or 0) + 1:04d}"


class Database:
    """Thread-safe for the API: one connection guarded by a lock."""

    def __init__(self, path: Path, upgrades: list[UpgradeStep] | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._lock = threading.RLock()
        # Goes up whenever a person is added, renamed or removed, so the live view knows when
        # to read the names again without reading the database for every picture.
        self.people_changes = 0
        # A long wait for the write lock: another program may be upgrading the database.
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=60)
        self._conn.row_factory = sqlite3.Row
        try:
            self.upgrade_copy = prepare_schema(self._conn, path, upgrades)
        except BaseException:
            self._conn.close()
            raise
        self._conn.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        with self._lock:  # a write in progress finishes first
            self._conn.close()

    def _write(self, sql: str, params: tuple = ()) -> None:
        with self._lock, self._conn:
            self._conn.execute(sql, params)

    def _read(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    # Subjects -----------------------------------------------------------------

    def next_subject_id(self) -> str:
        """Never reissues an ID, even of a deleted subject: its alerts are kept and would pass
        to the new person. Alerts and the append-only audit log (enrolment logs the ID)
        remember IDs whose subject row is gone."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT MAX(CAST(SUBSTR(value, 5) AS INTEGER)) FROM (
                    SELECT id AS value FROM subjects
                    UNION ALL SELECT subject_id FROM alerts
                    UNION ALL SELECT subject FROM audit
                )
                WHERE value GLOB 'SUB-[0-9]*' AND SUBSTR(value, 5) NOT GLOB '*[^0-9]*'
                """
            ).fetchone()
        return f"SUB-{(row[0] or 0) + 1:04d}"

    def add_subject(
        self,
        subject_id: str,
        name: str,
        created_by: str,
        quality: float,
        photos: list[Path],
        alias: str = "",
        notes: str = "",
        tags: list[str] | None = None,
        consent_by: str | None = None,
    ) -> Subject:
        now = _now()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO subjects (id, name, alias, notes, tags, created_at, created_by,
                                      quality, photos, consent_by, consent_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    subject_id, name, alias, notes, json.dumps(tags or []), now, created_by,
                    quality, json.dumps([str(p) for p in photos]), consent_by,
                    now if consent_by else None,
                ),
            )  # fmt: skip
            for i, path in enumerate(photos):
                self._conn.execute(
                    "INSERT INTO subject_photos (subject_id, path, main, added_at, added_by)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (subject_id, str(path), int(i == 0), now, created_by),
                )
        self.people_changes += 1
        subject = self.get_subject(subject_id)
        assert subject is not None
        return subject

    def get_subject(self, subject_id: str) -> Subject | None:
        rows = self._read("SELECT * FROM subjects WHERE id = ?", (subject_id,))
        return _subject(rows[0], self.list_photos(subject_id)) if rows else None

    def list_subjects(self) -> list[Subject]:
        photos: dict[str, list[SubjectPhoto]] = {}
        for photo in self._photos("SELECT * FROM subject_photos ORDER BY main DESC, id"):
            photos.setdefault(photo.subject_id, []).append(photo)
        rows = self._read("SELECT * FROM subjects ORDER BY id DESC")
        return [_subject(r, photos.get(r["id"], [])) for r in rows]

    # Photos ---------------------------------------------------------------------

    def list_photos(self, subject_id: str) -> list[SubjectPhoto]:
        """A person's photos, the main photo first, then oldest first."""
        return self._photos(
            "SELECT * FROM subject_photos WHERE subject_id = ? ORDER BY main DESC, id",
            (subject_id,),
        )

    def _photos(self, sql: str, params: tuple = ()) -> list[SubjectPhoto]:
        return [
            SubjectPhoto(
                id=r["id"], subject_id=r["subject_id"], path=r["path"], main=bool(r["main"]),
                added_at=r["added_at"], added_by=r["added_by"],
            )
            for r in self._read(sql, params)
        ]  # fmt: skip

    def add_photo(
        self,
        subject_id: str,
        path: Path,
        added_by: str,
        template: Template,
        quality: float,
        outcome: str,
    ) -> SubjectPhoto:
        """Save a new photo and the face data built from all the person's photos, in one
        step with the log entry. Face data for other models is removed, to be rebuilt from
        all the photos. If anything fails, nothing is changed."""
        with self._lock, self._conn:
            photo_id = self._conn.execute(
                "INSERT INTO subject_photos (subject_id, path, main, added_at, added_by)"
                " VALUES (?, ?, 0, ?, ?)",
                (subject_id, str(path), _now(), added_by),
            ).lastrowid
            self._replace_template(subject_id, template, quality)
            self._audit(added_by, "Add photo", subject_id, outcome.format(id=photo_id))
        return next(p for p in self.list_photos(subject_id) if p.id == photo_id)

    def remove_photo(
        self,
        subject_id: str,
        photo_id: int,
        operator: str,
        template: Template,
        quality: float,
        outcome: str,
        delete_file: Callable[[Path], None],
    ) -> None:
        """Remove a photo with the face data rebuilt from the others, in one step.

        `delete_file` deletes the photo before the change is saved: if it raises (the file
        is still there), nothing is changed. A main photo removed passes "main" to the
        oldest photo left. Raises KeyError or LastPhotoError too; then nothing changed.
        """
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT path, main FROM subject_photos WHERE id = ? AND subject_id = ?",
                (photo_id, subject_id),
            ).fetchone()
            if row is None:
                raise KeyError(photo_id)
            count = self._conn.execute(
                "SELECT COUNT(*) FROM subject_photos WHERE subject_id = ?", (subject_id,)
            ).fetchone()[0]
            if count <= 1:
                raise LastPhotoError(photo_id)
            self._conn.execute("DELETE FROM subject_photos WHERE id = ?", (photo_id,))
            if row["main"]:
                self._conn.execute(
                    "UPDATE subject_photos SET main = 1 WHERE id = (SELECT MIN(id) FROM"
                    " subject_photos WHERE subject_id = ?)",
                    (subject_id,),
                )
            self._replace_template(subject_id, template, quality)
            self._audit(operator, "Remove photo", subject_id, outcome)
            delete_file(Path(row["path"]))  # last: a failure here undoes all of the above

    def set_main_photo(self, subject_id: str, photo_id: int, operator: str) -> None:
        with self._lock, self._conn:
            found = self._conn.execute(
                "SELECT 1 FROM subject_photos WHERE id = ? AND subject_id = ?",
                (photo_id, subject_id),
            ).fetchone()
            if found is None:
                raise KeyError(photo_id)
            self._conn.execute(
                "UPDATE subject_photos SET main = (id = ?) WHERE subject_id = ?",
                (photo_id, subject_id),
            )
            self._audit(
                operator, "Main photo", subject_id, f"Photo {photo_id} is now the main photo"
            )

    def _replace_template(self, subject_id: str, template: Template, quality: float) -> None:
        """Inside a transaction: the new face data, and none for other models."""
        self._conn.execute("UPDATE subjects SET quality = ? WHERE id = ?", (quality, subject_id))
        self._conn.execute("DELETE FROM templates WHERE subject_id = ?", (subject_id,))
        self._conn.execute(
            "INSERT INTO templates VALUES (?, ?, ?, ?, ?, ?)",
            (
                template.template_id, template.model_name, template.n_photos, template.k_views,
                template.vector.astype(np.float32).tobytes(), _now(),
            ),
        )  # fmt: skip

    def _audit(self, operator: str, action: str, subject: str, outcome: str) -> None:
        """Inside a transaction: an activity log entry saved with the change it describes."""
        self._conn.execute(
            "INSERT INTO audit (time, operator, action, subject, outcome) VALUES (?, ?, ?, ?, ?)",
            (_now(), operator, action, subject, outcome),
        )

    def update_subject(self, subject_id: str, **changes: object) -> list[str]:
        """Change the name, other name, notes or tags. Returns the fields that changed.

        The photo, face data and consent are never changed here.
        """
        unknown = set(changes) - set(SUBJECT_FIELDS)
        if unknown:
            raise ValueError(f"These can't be edited: {', '.join(sorted(unknown))}")
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM subjects WHERE id = ?", (subject_id,)
            ).fetchone()
            if row is None:
                raise KeyError(subject_id)
            current = _subject(row, [])
            changed = [
                f for f in SUBJECT_FIELDS if f in changes and changes[f] != getattr(current, f)
            ]
            for name in changed:
                value = changes[name]
                stored = json.dumps(value) if name == "tags" else value
                self._conn.execute(
                    f"UPDATE subjects SET {name} = ? WHERE id = ?",  # noqa: S608 — fixed names
                    (stored, subject_id),
                )
            if changed:
                self.people_changes += 1
        return changed

    def record_consent(self, subject_id: str, by: str) -> Subject:
        """Record that `by` confirmed the person's consent, now. Only once per person."""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE subjects SET consent_by = ?, consent_at = ? "
                "WHERE id = ? AND consent_by IS NULL",
                (by, _now(), subject_id),
            )
        subject = self.get_subject(subject_id)
        if subject is None:
            raise KeyError(subject_id)
        if cursor.rowcount == 0:
            raise ValueError("Consent is already recorded for this person.")
        return subject

    def delete_subject(self, subject_id: str) -> None:
        self._write("DELETE FROM subjects WHERE id = ?", (subject_id,))
        self.people_changes += 1

    # Templates ------------------------------------------------------------------

    def save_template(self, template: Template) -> None:
        self._write(
            "INSERT OR REPLACE INTO templates VALUES (?, ?, ?, ?, ?, ?)",
            (
                template.template_id, template.model_name, template.n_photos, template.k_views,
                template.vector.astype(np.float32).tobytes(), _now(),
            ),
        )  # fmt: skip

    def get_template(self, subject_id: str, model: str) -> Template | None:
        rows = self._read(
            "SELECT * FROM templates WHERE subject_id = ? AND model = ?", (subject_id, model)
        )
        if not rows:
            return None
        r = rows[0]
        return Template(
            template_id=r["subject_id"],
            model_name=r["model"],
            n_photos=r["n_photos"],
            k_views=r["k_views"],
            vector=np.frombuffer(r["vector"], dtype=np.float32).copy(),
        )

    # Recordings -------------------------------------------------------------------

    def add_recording(self, path: Path, name: str, camera: str, duration_s: float) -> Recording:
        existing = self._read("SELECT * FROM recordings WHERE path = ?", (str(path),))
        if existing:
            return Recording(**dict(existing[0]))
        with self._lock:
            recording_id = _next_id(self._conn, "recordings", "REC-")
        self._write(
            "INSERT INTO recordings VALUES (?, ?, ?, ?, ?, ?)",
            (recording_id, name, str(path), camera, duration_s, _now()),
        )
        return self.get_recording(recording_id)  # type: ignore[return-value]

    def get_recording(self, recording_id: str) -> Recording | None:
        rows = self._read("SELECT * FROM recordings WHERE id = ?", (recording_id,))
        return Recording(**dict(rows[0])) if rows else None

    def rename_recording(self, recording_id: str, name: str) -> None:
        """Only the name shown changes; the file and its path stay as they are."""
        self._write("UPDATE recordings SET name = ? WHERE id = ?", (name, recording_id))

    def delete_recording(self, recording_id: str) -> None:
        self._write("DELETE FROM recordings WHERE id = ?", (recording_id,))

    def list_recordings(self) -> list[Recording]:
        return [
            Recording(**dict(r)) for r in self._read("SELECT * FROM recordings ORDER BY id DESC")
        ]

    # Alerts -------------------------------------------------------------------------

    def next_alert_number(self) -> int:
        """The next sighting number: never one given out before, also if its sighting was
        discarded since."""
        with self._lock:
            highest = int(_next_id(self._conn, "alerts", "ALT-")[4:])
            row = self._conn.execute("SELECT last FROM numbers WHERE name = 'alert'").fetchone()
            return max(highest, (row[0] if row else 0) + 1)

    def take_alert_number(self, at_least: int) -> int:
        """Give out a sighting number (at least `at_least`) and remember it, in one step."""
        with self._lock, self._conn:
            number = max(at_least, self.next_alert_number())
            self._conn.execute(
                "INSERT INTO numbers (name, last) VALUES ('alert', ?)"
                " ON CONFLICT(name) DO UPDATE SET last = excluded.last",
                (number,),
            )
        return number

    def discard_alert(self, alert_id: str, operator: str) -> bool:
        """Delete the sighting's row and log who did it, in one step (its pictures are already
        gone). The log names only the sighting number."""
        with self._lock, self._conn:
            gone = self._conn.execute("DELETE FROM alerts WHERE id = ?", (alert_id,)).rowcount
            if gone:
                self._conn.execute(
                    "INSERT INTO audit (time, operator, action, subject, outcome)"
                    " VALUES (?, ?, 'Discard sighting', '—', ?)",
                    (_now(), operator, alert_id),
                )
        return bool(gone)

    def upsert_alert(self, alert: LiveAlert, evidence: Path, quiet: bool = False) -> None:
        """Save a new sighting or update it. `quiet` counts only when the sighting is first
        saved: later updates never change it, so it can't start ringing later."""
        self._write(
            """
            INSERT INTO alerts (id, subject_id, source_id, raised_at, updated_at, best_score,
                                best_quality, frames_seen, in_view_s, status, evidence_dir,
                                quiet, kept_from)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                updated_at = excluded.updated_at, best_score = excluded.best_score,
                best_quality = excluded.best_quality, frames_seen = excluded.frames_seen,
                in_view_s = excluded.in_view_s
            """,
            (
                alert.alert_id, alert.subject_id, alert.source_id, alert.raised_at, _now(),
                alert.best_score, alert.best_quality, alert.frames_seen, alert.in_view_s,
                alert.status, str(evidence), int(quiet), alert.raised_at,
            ),
        )  # fmt: skip

    def set_alert_status(self, alert_id: str, status: str) -> None:
        if status not in ALERT_STATUSES:
            raise ValueError(f"Unknown alert status {status!r}")
        resolved_at = _now() if status in RESOLVED_STATUSES else None
        self._write(
            "UPDATE alerts SET status = ?, resolved_at = ? WHERE id = ?",
            (status, resolved_at, alert_id),
        )

    def change_answer(
        self, alert_id: str, status: str, operator: str, revision: int, action: str, outcome: str
    ) -> StoredAlert:
        """Answer a sighting, mark it "not sure", or put it back in To check ("unverified").

        Checks and changes in one step: only if nobody changed the answer since `revision`
        (what the person was looking at) and the photos still exist. The activity log entry
        is written in the same step, so the log and the answer never disagree.
        Raises KeyError, AnswerConflictError, PhotosGoneError or ValueError; then nothing changed.
        """
        allowed_from = {
            "confirmed": PENDING_STATUSES,
            "rejected": PENDING_STATUSES,
            "escalated": ("unverified",),
            "unverified": RESOLVED_STATUSES,  # undo
        }
        if status not in allowed_from:
            raise ValueError(f"Unknown alert status {status!r}")
        resolved = status in RESOLVED_STATUSES
        placeholders = ", ".join("?" for _ in allowed_from[status])
        # Back in To check: its keeping time starts again, so pictures of an old sighting
        # aren't deleted minutes after an undo.
        undo = status == "unverified"
        restart = ", kept_from = ?, delete_warned_at = NULL" if undo else ""
        with self._lock, self._conn:
            changed = self._conn.execute(
                f"""
                UPDATE alerts SET status = ?, resolved_at = ?, answered_by = ?,
                                  revision = revision + 1{restart}
                WHERE id = ? AND revision = ? AND photos_deleted_at IS NULL
                  AND status IN ({placeholders})
                """,  # noqa: S608 — only fixed text and "?" placeholders are formatted in
                (
                    status, _now() if resolved else None, operator if resolved else None,
                    *((_now(),) if undo else ()),
                    alert_id, revision, *allowed_from[status],
                ),
            ).rowcount  # fmt: skip
            if not changed:
                row = self._conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,))
                current = row.fetchone()
                if current is None:
                    raise KeyError(alert_id)
                if current["photos_deleted_at"]:
                    raise PhotosGoneError(alert_id)
                raise AnswerConflictError(alert_id)  # changed meanwhile, or not in that state
            self._conn.execute(
                "INSERT INTO audit (time, operator, action, subject, outcome)"
                " SELECT ?, ?, ?, subject_id, ? FROM alerts WHERE id = ?",
                (_now(), operator, action, outcome, alert_id),
            )
        alert = self.get_alert(alert_id)
        assert alert is not None
        return alert

    def claim_photo_deletion(self, alert_id: str, status: str, resolved_before: str) -> bool:
        """Mark an answered sighting's photos as deleted, if it still has the answer `status`
        and was answered before `resolved_before`. After this its answer can't be changed, so
        the clean-up can delete the photos without racing an undo."""
        if status not in RESOLVED_STATUSES:
            raise ValueError(f"Not an answer: {status!r}")
        with self._lock, self._conn:
            return bool(
                self._conn.execute(
                    """
                    UPDATE alerts SET photos_deleted_at = ?
                    WHERE id = ? AND photos_deleted_at IS NULL AND resolved_at < ?
                      AND status = ?
                    """,
                    (_now(), alert_id, resolved_before, status),
                ).rowcount
            )

    def mark_deletion_warnings(self, kept_before: str, warned_at: str | None = None) -> list[str]:
        """Start the warning for unanswered sightings kept since before `kept_before` (their
        pictures will be deleted after the warning period). Returns the sightings warned now."""
        placeholders = ", ".join("?" for _ in PENDING_STATUSES)
        with self._lock, self._conn:
            ids = [
                r[0]
                for r in self._conn.execute(
                    f"""
                    SELECT id FROM alerts
                    WHERE status IN ({placeholders}) AND photos_deleted_at IS NULL
                      AND delete_warned_at IS NULL AND kept_from < ?
                    """,  # noqa: S608 — only "?" placeholders are formatted in
                    (*PENDING_STATUSES, kept_before),
                )
            ]
            self._conn.executemany(
                "UPDATE alerts SET delete_warned_at = ? WHERE id = ?",
                [(warned_at or _now(), alert_id) for alert_id in ids],
            )
        return ids

    def claim_unanswered_deletion(
        self, alert_id: str, kept_before: str, warned_before: str
    ) -> str | None:
        """An unanswered sighting kept since before `kept_before`, whose warning started before
        `warned_before`, leaves To check ("unanswered") and its photos are marked deleted, in
        one step, so nobody answers it while they are deleted. Returns its old status (to put
        back if the deletion fails), or None if it doesn't qualify (any more)."""
        placeholders = ", ".join("?" for _ in PENDING_STATUSES)
        with self._lock, self._conn:
            row = self._conn.execute(
                f"""
                SELECT status FROM alerts
                WHERE id = ? AND status IN ({placeholders}) AND photos_deleted_at IS NULL
                  AND kept_from < ? AND delete_warned_at IS NOT NULL AND delete_warned_at < ?
                """,  # noqa: S608 — only "?" placeholders are formatted in
                (alert_id, *PENDING_STATUSES, kept_before, warned_before),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                "UPDATE alerts SET status = 'unanswered', photos_deleted_at = ?,"
                " revision = revision + 1 WHERE id = ?",
                (_now(), alert_id),
            )
        return row[0]

    def release_unanswered_deletion(self, alert_id: str, status: str) -> None:
        """The photos could not be deleted after all: back in To check as it was."""
        self._write(
            "UPDATE alerts SET status = ?, photos_deleted_at = NULL, revision = revision + 1"
            " WHERE id = ? AND status = 'unanswered'",
            (status, alert_id),
        )

    def release_photo_deletion(self, alert_id: str) -> None:
        """The photos could not be deleted after all: they are still there."""
        self._write("UPDATE alerts SET photos_deleted_at = NULL WHERE id = ?", (alert_id,))

    def mark_photos_deleted(self, alert_id: str) -> None:
        """The photos are already gone (for example deleted by an older SightTrack)."""
        self._write(
            "UPDATE alerts SET photos_deleted_at = ? WHERE id = ? AND photos_deleted_at IS NULL",
            (_now(), alert_id),
        )

    def get_alert(self, alert_id: str) -> StoredAlert | None:
        rows = self._read("SELECT * FROM alerts WHERE id = ?", (alert_id,))
        return _alert(rows[0]) if rows else None

    def list_alerts(self, subject_id: str | None = None) -> list[StoredAlert]:
        """Newest first; only one person's if `subject_id` is given."""
        if subject_id is None:
            rows = self._read("SELECT * FROM alerts ORDER BY raised_at DESC, id DESC")
        else:
            rows = self._read(
                "SELECT * FROM alerts WHERE subject_id = ? ORDER BY raised_at DESC, id DESC",
                (subject_id,),
            )
        return [_alert(r) for r in rows]

    def list_all_cameras(self) -> list[Camera]:
        """Every camera ever saved, removed ones too (their names stay with their sightings)."""
        return [_camera(r) for r in self._read("SELECT * FROM cameras ORDER BY rowid")]

    # Cameras ------------------------------------------------------------------------

    def add_camera(
        self,
        kind: str,
        name: str,
        added_by: str,
        device: str | None = None,
        device_name: str | None = None,
    ) -> Camera:
        """Save a new camera under the next free number (CAM-01, CAM-02, …).

        A number is never given out twice: not one a removed camera had (its row is kept)
        nor one that old sightings mention, even if they come from an older database.
        """
        with self._lock, self._conn:
            ids = [r[0] for r in self._conn.execute("SELECT id FROM cameras")]
            ids += [r[0] for r in self._conn.execute("SELECT DISTINCT source_id FROM alerts")]
            numbers = [int(m.group(1)) for i in ids if (m := _CAMERA_ID.fullmatch(i))]
            camera_id = f"CAM-{max(numbers, default=0) + 1:02d}"
            self._conn.execute(
                """
                INSERT INTO cameras
                    (id, name, kind, device, device_name, added_by, added_at, keep_watching)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (camera_id, name, kind, device, device_name, added_by, _now(), kind != "live"),
            )
        camera = self.get_camera(camera_id)
        assert camera is not None
        return camera

    def get_camera(self, camera_id: str) -> Camera | None:
        rows = self._read("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        return _camera(rows[0]) if rows else None

    def list_cameras(self) -> list[Camera]:
        """Cameras not removed, oldest first."""
        rows = self._read("SELECT * FROM cameras WHERE removed_at IS NULL ORDER BY rowid")
        return [_camera(r) for r in rows]

    def update_camera(self, camera_id: str, **changes: object) -> None:
        unknown = set(changes) - set(CAMERA_FIELDS)
        if unknown:
            raise ValueError(f"Unknown camera fields: {', '.join(sorted(unknown))}")
        if not changes:
            return
        columns = ", ".join(f"{name} = ?" for name in changes)
        self._write(
            f"UPDATE cameras SET {columns} WHERE id = ?",  # noqa: S608 — names checked above
            (*changes.values(), camera_id),
        )

    def remove_camera(self, camera_id: str) -> None:
        """Mark a camera removed; its row (and name) stays for its old sightings."""
        self._write(
            "UPDATE cameras SET removed_at = ? WHERE id = ? AND removed_at IS NULL",
            (_now(), camera_id),
        )

    # Accounts -----------------------------------------------------------------------

    def count_accounts(self) -> int:
        return self._read("SELECT COUNT(*) FROM accounts")[0][0]

    def _insert_account(self, name: str, password_hash: str, role: str, by: str) -> int:
        """Inside a transaction. Names are unique however they are written."""
        key = name_key(name)
        if self._conn.execute("SELECT 1 FROM accounts WHERE name_key = ?", (key,)).fetchone():
            raise AccountError(f"There is already an account called {name}. Choose another name.")
        now = _now()
        cursor = self._conn.execute(
            "INSERT INTO accounts (name, name_key, password_hash, role, created_at, created_by,"
            " password_changed_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, key, password_hash, role, now, by, now),
        )
        return int(cursor.lastrowid)

    def create_first_owner(self, name: str, password_hash: str) -> Account:
        """The owner account, only while there are no accounts at all. Checked and saved in
        one step, so two people sending it at the same moment can't both make one."""
        with self._lock, self._conn:
            if self._conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]:
                raise AccountError("SightTrack already has an owner. Sign in instead.")
            account_id = self._insert_account(name, password_hash, "owner", name)
            self._audit(name, "Add account", "—", f"{name} · owner · the first account")
        return self._account_by_id(account_id)

    def add_account(self, name: str, password_hash: str, role: str, by: str) -> Account:
        with self._lock, self._conn:
            account_id = self._insert_account(name, password_hash, role, by)
            self._audit(by, "Add account", "—", f"{name} · {role}")
        return self._account_by_id(account_id)

    def _account_by_id(self, account_id: int) -> Account:
        account = self.get_account(account_id)
        assert account is not None
        return account

    def get_account(self, account_id: int) -> Account | None:
        rows = self._read("SELECT * FROM accounts WHERE id = ?", (account_id,))
        return _account(rows[0]) if rows else None

    def find_account(self, name: str) -> tuple[Account, str] | None:
        """The account with this name and its password hash (for checking a password only)."""
        rows = self._read("SELECT * FROM accounts WHERE name_key = ?", (name_key(name),))
        return (_account(rows[0]), rows[0]["password_hash"]) if rows else None

    def list_accounts(self) -> list[Account]:
        return [_account(r) for r in self._read("SELECT * FROM accounts ORDER BY name_key")]

    def _keep_an_owner(self, account_id: int, doing: str) -> None:
        """Inside a transaction: refuse to leave SightTrack without an owner."""
        others = self._conn.execute(
            "SELECT COUNT(*) FROM accounts WHERE role = 'owner' AND id != ?", (account_id,)
        ).fetchone()[0]
        if others == 0:
            raise AccountError(
                f"This is the only owner, so it can’t be {doing}. Make someone else an owner first."
            )

    def _locked_account(self, account_id: int) -> sqlite3.Row:
        row = self._conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise KeyError(account_id)
        return row

    def set_role(self, account_id: int, role: str, by: str) -> Account:
        """Change the role. Their sessions end, so open pages show what the new role may do."""
        with self._lock, self._conn:
            row = self._locked_account(account_id)
            if row["role"] != role:
                if row["role"] == "owner":
                    self._keep_an_owner(account_id, "made staff")
                self._conn.execute("UPDATE accounts SET role = ? WHERE id = ?", (role, account_id))
                self._conn.execute("DELETE FROM sessions WHERE account_id = ?", (account_id,))
                self._audit(by, "Change role", "—", f"{row['name']} · {row['role']} → {role}")
        return self._account_by_id(account_id)

    def set_password(
        self,
        account_id: int,
        password_hash: str,
        by: str,
        action: str = "Change password",
        keep_session: str | None = None,
    ) -> Account:
        """A new password. Every session of the account ends (but `keep_session`, the one
        that made the change), and any wait after wrong tries is lifted."""
        with self._lock, self._conn:
            row = self._locked_account(account_id)
            self._conn.execute(
                "UPDATE accounts SET password_hash = ?, password_changed_at = ? WHERE id = ?",
                (password_hash, _now(), account_id),
            )
            self._conn.execute(
                "DELETE FROM sessions WHERE account_id = ? AND token_hash IS NOT ?",
                (account_id, keep_session),
            )
            self._conn.execute(
                "DELETE FROM sign_in_waits WHERE name_key = ?", (_hashed(row["name_key"]),)
            )
            self._audit(by, action, "—", row["name"])
        return self._account_by_id(account_id)

    def remove_account(self, account_id: int, by: str) -> Account:
        """Remove an account; its sessions end with it. Log entries keep its name."""
        with self._lock, self._conn:
            row = self._locked_account(account_id)
            if row["role"] == "owner":
                self._keep_an_owner(account_id, "removed")
            self._conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            self._audit(by, "Remove account", "—", f"{row['name']} · {row['role']}")
        return _account(row)

    # Sessions -----------------------------------------------------------------------

    def start_session(self, account_id: int, token_hash: str, now: float) -> None:
        with self._lock, self._conn:
            self._conn.execute(  # tidy away sessions that have ended
                "DELETE FROM sessions WHERE last_used_at < ? OR started_at < ?",
                (now - SESSION_IDLE_S, now - SESSION_MAX_S),
            )
            self._conn.execute(
                "INSERT INTO sessions (token_hash, account_id, started_at, last_used_at)"
                " VALUES (?, ?, ?, ?)",
                (token_hash, account_id, now, now),
            )

    def session_account(self, token_hash: str, now: float, use: bool = True) -> Account | None:
        """Whose session this is, or None if it has ended. `use` counts it as used."""
        with self._lock:
            row = self._conn.execute(
                "SELECT s.started_at, s.last_used_at, a.* FROM sessions s"
                " JOIN accounts a ON a.id = s.account_id WHERE s.token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            if (
                now - row["last_used_at"] > SESSION_IDLE_S
                or now - row["started_at"] > SESSION_MAX_S
            ):
                with self._conn:
                    self._conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                return None
            if use and now - row["last_used_at"] >= SESSION_TOUCH_S:
                with self._conn:
                    self._conn.execute(
                        "UPDATE sessions SET last_used_at = ? WHERE token_hash = ?",
                        (now, token_hash),
                    )
            return _account(row)

    def end_session(self, token_hash: str) -> None:
        self._write("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def end_all_sessions(self) -> None:
        self._write("DELETE FROM sessions")

    # Waiting after wrong passwords ------------------------------------------------

    def take_sign_in_try(self, name: str, now: float) -> tuple[float, float]:
        """Count a try with this name (an account or not) before its password is checked,
        in one step, so tries sent at the same moment can't all slip in before the first
        is counted. Returns (still_to_wait, wait_if_wrong): when still_to_wait is above 0
        the try was refused and not counted; otherwise wait_if_wrong is the wait this try
        starts if its password is wrong. A right password clears the count."""
        key = _wait_key(name)
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT failures, wait_until FROM sign_in_waits WHERE name_key = ?", (key,)
            ).fetchone()
            if row and row[1] > now:
                return row[1] - now, 0.0
            failures = (row[0] if row else 0) + 1
            wait = wait_after(failures)
            self._conn.execute(
                "INSERT OR REPLACE INTO sign_in_waits (name_key, failures, wait_until)"
                " VALUES (?, ?, ?)",
                (key, failures, now + wait),
            )
        return 0.0, wait

    def clear_wrong_tries(self, name: str) -> None:
        self._write("DELETE FROM sign_in_waits WHERE name_key = ?", (_wait_key(name),))

    # Backups ------------------------------------------------------------------------

    def snapshot(self) -> bytes:
        """The whole database as one consistent copy, in memory, using SQLite's backup
        function. It holds the database for the moment the copy takes (milliseconds), so
        cameras and alerts go on; the copy never touches the disk unencrypted."""
        copy = sqlite3.connect(":memory:")
        try:
            with self._lock:
                self._conn.backup(copy)
            return copy.serialize()
        finally:
            copy.close()

    # Audit log ----------------------------------------------------------------------

    def log(self, operator: str, action: str, subject: str, outcome: str) -> None:
        self._write(
            "INSERT INTO audit (time, operator, action, subject, outcome) VALUES (?, ?, ?, ?, ?)",
            (_now(), operator, action, subject, outcome),
        )

    def audit_log(self) -> list[AuditEntry]:
        rows = self._read(
            "SELECT time, operator, action, subject, outcome FROM audit ORDER BY id DESC"
        )
        return [AuditEntry(**dict(r)) for r in rows]


def _subject(row: sqlite3.Row, photos: list[SubjectPhoto]) -> Subject:
    return Subject(
        id=row["id"],
        name=row["name"],
        alias=row["alias"],
        notes=row["notes"],
        tags=json.loads(row["tags"]),
        created_at=row["created_at"],
        created_by=row["created_by"],
        quality=row["quality"],
        photos=[p.path for p in photos],
        consent_by=row["consent_by"],
        consent_at=row["consent_at"],
        photo_list=photos,
    )


_CAMERA_ID = re.compile(r"CAM-(\d+)")


def _camera(row: sqlite3.Row) -> Camera:
    return Camera(
        id=row["id"],
        name=row["name"],
        kind=row["kind"],
        device=row["device"],
        device_name=row["device_name"],
        mirror=bool(row["mirror"]),
        rotate180=bool(row["rotate180"]),
        stopped=bool(row["stopped"]),
        added_by=row["added_by"],
        added_at=row["added_at"],
        offline_since=row["offline_since"],
        removed_at=row["removed_at"],
        alert_hours=row["alert_hours"],
        keep_watching=bool(row["keep_watching"]),
    )


def _hashed(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _wait_key(name: str) -> str:
    """Waits are kept under a hash of the name typed: someone may type their password into
    the name box by mistake, and it must not end up in the database."""
    return _hashed(name_key(name))


def _account(row: sqlite3.Row) -> Account:
    return Account(
        id=row["id"],
        name=row["name"],
        role=row["role"],
        created_at=row["created_at"],
        created_by=row["created_by"],
        password_changed_at=row["password_changed_at"],
    )


def _alert(row: sqlite3.Row) -> StoredAlert:
    values = dict(row)
    values["quiet"] = bool(values["quiet"])
    return StoredAlert(**values)


def store_reference_photos(data_dir: Path, subject_id: str, photos: list[Path]) -> list[Path]:
    """Copy reference photos into data/subjects/<id>/ so templates can be rebuilt for any model."""
    folder = data_dir / "subjects" / subject_id
    folder.mkdir(parents=True, exist_ok=True)
    stored = []
    for i, photo in enumerate(photos, start=1):
        target = folder / f"ref_{i}{photo.suffix.lower() or '.jpg'}"
        shutil.copyfile(photo, target)
        stored.append(target)
    return stored
