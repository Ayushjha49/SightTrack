"""Garbage collection (WORKFLOW §6): keep only what is still needed.

- Evidence of answered sightings is deleted a set time after the answer: "Someone else"
  after `rejected_retention_days`, "It's them" after `evidence_retention_days`. Sightings
  nobody answered keep theirs for `unanswered_retention_days`, and never less than
  `deletion_warning_days` after the app started saying when they will go; then they leave To
  check as "unanswered". The text of a sighting always stays. Each sighting is marked first
  ("photos deleted"), in one database step that checks it is still as it was, so an answer
  can't change while its photos are being deleted. If the deletion fails, the mark is taken
  off again. Answered alerts whose folder is already gone are marked
  too.
- Evidence folders with no matching alert ("orphans") are kept and counted, never deleted
  automatically: an empty or replaced database (for example after moving spyder.db aside)
  would make every folder look like one. `spyderweb gc --orphans` deletes them, except
  those changed in the last hour: live watch writes a new alert's images just before its
  database row.
- Recorded-video index caches are deleted when older than the max age, then
  oldest-first until the cache fits the size cap. This holds the index cache lock, so a
  search that is loading or saving an index finishes first.
- Quick-scan photos are deleted only by the server at startup (`purge_quick_scans`):
  quick scans live in server memory, so a running server may still be using them.
- Only what is really gone is reported as removed. A deletion that fails is counted in
  `failed` and the rest carries on.

The server runs this at startup and then every `storage.cleanup_interval_hours`
(`PeriodicCleanup`); `spyderweb gc` runs it once by hand.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from spyderweb.config import StorageConfig
from spyderweb.storage.db import (
    PENDING_STATUSES,
    RESOLVED_STATUSES,
    UPGRADE_COPY_PATTERN,
    Database,
)
from spyderweb.storage.locks import index_cache_lock

logger = logging.getLogger(__name__)

ORPHAN_GRACE_S = 3600  # an orphan folder this recent may be a new alert whose row is not saved yet


@dataclass
class GcReport:
    removed: list[Path] = field(default_factory=list)
    evidence: int = 0
    index_caches: int = 0
    quick_scans: int = 0
    upgrade_copies: int = 0
    orphans_kept: int = 0  # evidence folders with no alert row, left in place
    unanswered: list[str] = field(default_factory=list)  # left To check: pictures deleted
    warned: list[str] = field(default_factory=list)  # now say when their pictures go
    failed: int = 0  # items that could not be deleted

    @property
    def count(self) -> int:
        return len(self.removed)

    def summary(self) -> str:
        """Counts only: no names, ids or paths (this goes into the activity log)."""
        parts = [
            (self.evidence, "evidence folder", "evidence folders"),
            (self.index_caches, "index cache", "index caches"),
            (self.quick_scans, "quick-scan file", "quick-scan files"),
            (self.upgrade_copies, "database copy", "database copies"),
        ]
        text = " · ".join(f"{n} {one if n == 1 else many}" for n, one, many in parts if n)
        return f"Removed {text}"


def _size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _latest_change(folder: Path) -> float:
    """Newest modification time of the folder and the files in it."""
    times = [folder.stat().st_mtime]
    times += [f.stat().st_mtime for f in folder.iterdir()]
    return max(times)


def _remove(path: Path, report: GcReport, kind: str) -> bool:
    """Delete `path`; count it only if it is really gone. Never raises."""
    try:
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass
    if path.exists():
        report.failed += 1
        return False
    report.removed.append(path)
    setattr(report, kind, getattr(report, kind) + 1)
    return True


def purge_evidence(
    db: Database,
    evidence_root: Path,
    storage: StorageConfig,
    report: GcReport,
    delete_orphans: bool = False,
    orphan_grace_s: float = ORPHAN_GRACE_S,
    now: datetime | None = None,
) -> None:
    """Delete the pictures of sightings whose time is up (see `StorageConfig`). The text of
    the sighting stays. Each deletion is claimed in the database first, so an answer can't
    change while its pictures are deleted, and given back if they couldn't be."""
    now = now or datetime.now()
    report.warned += mark_deletion_warnings(db, storage, now)
    if not evidence_root.exists():
        return

    def stamp(days: int) -> str:
        return (now - timedelta(days=days)).isoformat(timespec="seconds")

    answered_before = {
        "confirmed": stamp(storage.evidence_retention_days),
        "rejected": stamp(storage.rejected_retention_days),
    }
    kept_before = stamp(storage.unanswered_retention_days)
    warned_before = stamp(storage.deletion_warning_days)
    alerts = {a.id: a for a in db.list_alerts()}
    for alert in alerts.values():
        if (
            alert.status in RESOLVED_STATUSES
            and not alert.photos_deleted_at
            and not (evidence_root / alert.id).exists()
        ):
            db.mark_photos_deleted(alert.id)
    for folder in evidence_root.iterdir():
        if not folder.is_dir():
            continue
        alert = alerts.get(folder.name)
        if alert is None:  # orphan
            try:
                recent = time.time() - _latest_change(folder) < orphan_grace_s
            except FileNotFoundError:
                continue  # removed while we looked
            if recent:
                continue  # probably a new alert whose row is not saved yet
            if delete_orphans:
                _remove(folder, report, "evidence")
            else:
                report.orphans_kept += 1
        elif alert.status in RESOLVED_STATUSES:
            if (
                alert.resolved_at
                and alert.resolved_at < answered_before[alert.status]
                and db.claim_photo_deletion(alert.id, alert.status, answered_before[alert.status])
            ) and not _remove(folder, report, "evidence"):
                db.release_photo_deletion(alert.id)  # still there: the answer can change
        elif alert.status in PENDING_STATUSES:
            old = db.claim_unanswered_deletion(alert.id, kept_before, warned_before)
            if old is not None:
                report.unanswered.append(alert.id)
                if not _remove(folder, report, "evidence"):
                    report.unanswered.remove(alert.id)
                    db.release_unanswered_deletion(alert.id, old)  # still there: to check


def mark_deletion_warnings(db: Database, storage: StorageConfig, now: datetime) -> list[str]:
    """Start saying "its pictures will be deleted on …" for unanswered sightings in their last
    `deletion_warning_days`."""
    days = storage.unanswered_retention_days - storage.deletion_warning_days
    return db.mark_deletion_warnings(
        (now - timedelta(days=days)).isoformat(timespec="seconds"),
        warned_at=now.isoformat(timespec="seconds"),
    )


def deletion_day(kept_from: str, warned_at: str, storage: StorageConfig) -> datetime:
    """When an unanswered sighting's pictures go: its time is up, and the warning has been shown
    for the whole warning period."""
    return max(
        datetime.fromisoformat(kept_from) + timedelta(days=storage.unanswered_retention_days),
        datetime.fromisoformat(warned_at) + timedelta(days=storage.deletion_warning_days),
    )


def purge_index_cache(cache_root: Path, max_age_days: int, max_gb: float, report: GcReport) -> None:
    if not cache_root.exists():
        return
    with index_cache_lock(cache_root, exclusive=True):
        folders = sorted(
            (p for p in cache_root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime
        )
        cutoff = time.time() - max_age_days * 86400
        kept = []
        for folder in folders:
            if folder.stat().st_mtime < cutoff:
                _remove(folder, report, "index_caches")
            else:
                kept.append(folder)

        budget = int(max_gb * 1024**3)
        sizes = {f: _size(f) for f in kept}
        total = sum(sizes.values())
        for folder in kept:  # oldest first
            if total <= budget:
                break
            if _remove(folder, report, "index_caches"):  # a failed one still takes space
                total -= sizes[folder]


def purge_quick_scans(folder: Path, before: float, report: GcReport) -> None:
    """Delete quick-scan photos older than `before` (server start). Server startup only."""
    if not folder.exists():
        return
    for path in folder.iterdir():
        try:
            stale = path.is_file() and path.stat().st_mtime < before
        except FileNotFoundError:
            continue
        if stale:
            _remove(path, report, "quick_scans")


def purge_upgrade_copies(database: Path, retention_days: int, report: GcReport) -> None:
    """Delete copies of the database taken before an upgrade, once they are old enough.

    The time in the name says when the copy was made (the file's own time is kept by
    some copy tools, so it is not used).
    """
    cutoff = datetime.now() - timedelta(days=retention_days)
    pattern = UPGRADE_COPY_PATTERN.format(stem=database.stem, suffix=database.suffix)
    for path in database.parent.glob(pattern):
        stamp = path.stem.rsplit("-copy-", 1)[-1]
        try:
            made = datetime.strptime(stamp, "%Y%m%d-%H%M%S")
        except ValueError:
            continue  # not one of ours
        if made < cutoff:
            _remove(path, report, "upgrade_copies")


def run_gc(
    db: Database,
    data_dir: Path,
    cache_dir: Path,
    storage: StorageConfig,
    delete_orphans: bool = False,
) -> GcReport:
    report = GcReport()
    purge_evidence(db, data_dir / "evidence", storage, report, delete_orphans)
    purge_index_cache(
        cache_dir, storage.index_cache_max_age_days, storage.index_cache_max_gb, report
    )
    purge_upgrade_copies(db.path, storage.upgrade_copy_retention_days, report)
    return report


class PeriodicCleanup:
    """Run `job(startup)` once now, then every `interval_s`, in a background thread.

    A failing run is logged and the schedule continues. `stop()` interrupts the wait
    between runs, so shutdown is not held up by the interval. `wait` (for tests) is
    called with the interval and returns True when the schedule should end.
    """

    def __init__(
        self,
        job: Callable[[bool], object],
        interval_s: float,
        wait: Callable[[float], bool] | None = None,
    ):
        self.job = job
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._wait = wait or self._stop.wait
        self.thread = threading.Thread(target=self._loop, name="spyder-cleanup", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout)

    def _loop(self) -> None:
        startup = True
        while not self._stop.is_set():
            try:
                self.job(startup)
            except Exception:  # noqa: BLE001 — a failed run must not end the schedule
                logger.exception("Data clean-up failed; it will run again at the next interval")
            startup = False
            if self._wait(self.interval_s):
                return
