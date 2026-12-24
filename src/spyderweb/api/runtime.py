"""Everything the API needs while running: models, watchlist, live sources, scan jobs.

One `Runtime` per server. Heavy work (live watch, indexing) runs in background
threads; results reach the browser through the event bus. Face models are shared
by every thread behind one lock (OpenCV's SFace is not thread-safe).
"""

from __future__ import annotations

import contextlib
import json
import logging
import shutil
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from spyderweb.api.annotate import annotate, match_label, to_jpeg
from spyderweb.api.events import EventBus
from spyderweb.api.face_crops import FaceCrops
from spyderweb.api.pages import OpenPages
from spyderweb.api.photo_searches import FOLDER as SEARCH_PHOTOS
from spyderweb.api.photo_searches import PhotoSearch, PhotoSearches, SearchFace
from spyderweb.backup.backups import Backups
from spyderweb.config import Settings
from spyderweb.description.attributes import ColourAttributes
from spyderweb.enrolment.service import ConsentRequiredError, enrol_subject, template_for
from spyderweb.enrolment.template import NoFaceError, build_template, template_from_face
from spyderweb.perception.engine import FaceEngine, load_image
from spyderweb.retrieval.indexing import load_or_index
from spyderweb.retrieval.search import group_appearances, outcome_summary, search_tracks
from spyderweb.retrieval.threshold import ThresholdInfo, threshold_for
from spyderweb.sources.addresses import AddressBook
from spyderweb.sources.devices import list_cameras
from spyderweb.sources.live import LiveSource, open_source
from spyderweb.sources.video import file_fingerprint, video_info
from spyderweb.storage.db import (
    PENDING_STATUSES,
    SCHEMA_VERSION,
    AnswerConflictError,
    Database,
    LastPhotoError,
    PhotosGoneError,
    Recording,
    StoredAlert,
    Subject,
)
from spyderweb.storage.gc import (
    GcReport,
    PeriodicCleanup,
    deletion_day,
    purge_evidence,
    purge_quick_scans,
    run_gc,
)
from spyderweb.storage.inuse import hold_data_folder, release_data_folder
from spyderweb.storage.locks import index_cache_lock
from spyderweb.storage.private import make_data_private, use_private_umask
from spyderweb.storage.saved_settings import save_choices, with_saved_choices
from spyderweb.types import Frame, SearchResult, Template
from spyderweb.watch.alerts import AlertEvent, AlertManager, LiveAlert
from spyderweb.watch.evidence import next_free_alert_number
from spyderweb.watch.hours import AlertHours, load_hours, outside_hours, parse_hours
from spyderweb.watch.runner import SYSTEM_OPERATOR, FaceDecision, LiveWatch
from spyderweb.watch.watchlist import Watchlist

logger = logging.getLogger(__name__)

RECONNECT_S = 3.0
SHUTDOWN_WAIT_S = 10.0  # the longest closing waits for camera and warm-up threads, in all
STATS_EVERY_S = 1.0
# Why a camera is off ("off" is not a fault: nothing is wrong with the camera).
STOPPED_BY_OPERATOR = "An owner turned it off."
STARTS_WHEN_TURNED_ON = "It starts only when an owner turns it on."
NOBODY_WATCHING = "Turned off because nobody had SightTrack open."
# A camera that doesn't keep watching when SightTrack is closed is turned off once nobody has
# had a signed-in page open for this long (a refresh or a change of page is far shorter).
NOBODY_WATCHING_S = 60.0
PAGE_CHECK_S = 1.0  # how often the server checks that rule
PICTURE_CHECK_S = 600.0  # how often sighting pictures whose time is up are deleted
SEARCH_PHOTO_CHECK_S = 60.0  # how often search photos over an hour old are deleted
RECORDING_NAME_MAX = 60  # like a camera's name
ADDRESS_MISSING = "This camera's address isn't saved on this computer. Add this camera again."


class AnswerRefusedError(RuntimeError):
    """An answer could not be changed. The message says why, in plain words."""


ANSWER_WORDS = {
    "confirmed": "answered “It’s them”",
    "rejected": "answered “Someone else”",
    "escalated": "marked “Not sure”",
    "unverified": "back in To check",
}


MAX_PHOTOS = 5  # photos a person can have


class PhotoRefusedError(ValueError):
    """A photo can't be added or removed. The message says why, in plain words."""


class PhotoCheckNeededError(RuntimeError):
    """The face may be someone else: it is added only when the person confirms."""


class PhotoDeleteError(RuntimeError):
    """Saved photos could not be deleted, so nothing was removed. The message is plain."""


def delete_files(folder: Path, files: Sequence[Path] = ()) -> bool:
    """Delete a folder (and any listed files in it); True only if all of it is gone."""
    with contextlib.suppress(OSError):
        shutil.rmtree(folder)
    for file in files:
        if file.is_relative_to(folder):
            with contextlib.suppress(OSError):
                file.unlink(missing_ok=True)
    return not folder.exists() and not any(f.exists() for f in files if f.is_relative_to(folder))


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class LockedEngine:
    """FaceEngine whose inference is serialised across threads."""

    def __init__(self, engine: FaceEngine):
        self._engine = engine
        self._lock = threading.Lock()
        self.model_name = engine.model_name
        self.dim = engine.dim
        self.detector = engine.detector
        self.recognizer = engine.recognizer

    def analyze(self, image, quality_gate=None):
        with self._lock:
            return self._engine.analyze(image, quality_gate)

    def embed_crop(self, crop):
        with self._lock:
            return self._engine.embed_crop(crop)

    def largest_face(self, image):
        with self._lock:
            return self._engine.largest_face(image)

    def find_faces(self, image):
        """Only where the faces are; nothing is embedded."""
        with self._lock:
            return self._engine.detector.detect(image)


@dataclass
class QuickScan:
    id: str
    template: Template
    photo: Path
    quality: float
    armed_at: str
    operator: str


@dataclass
class SourceState:
    id: str
    name: str
    kind: str  # replay | live | network
    spec: str
    # connecting | online | offline (a fault) | off (turned off) | ended (replay finished) |
    # stopped (removed)
    status: str = "connecting"
    error: str = ""
    resolution: str = "—"
    fps: float = 0.0
    faces_seen: int = 0
    started_at: str = field(default_factory=now)
    latest_jpeg: bytes = b""
    stop: threading.Event = field(default_factory=threading.Event)
    watch: LiveWatch | None = None
    announced_tracks: set[int] = field(default_factory=set)
    stats_window_start: float = 0.0
    frames_in_window: int = 0
    alerts: AlertManager | None = None  # survives loops and reconnects (keeps the cooldown)
    stopped_by_operator: bool = False  # an owner turned it off (saved: stays off on restart)
    off: str = ""  # why the camera is off ("": it is meant to be running)
    # Keeps watching when nobody has SightTrack open, and starts with it. When False the
    # camera starts only when an owner turns it on, and goes off when nobody is watching.
    keep_watching: bool = True
    mirror: bool = False  # flip left-right (applied before detection, so boxes stay readable)
    rotate180: bool = False  # upside-down mount (ceiling CCTV)
    # When the camera first went offline; kept through failed retries, cleared by a picture.
    offline_since: str | None = None
    device_name: str | None = None  # a computer camera's name, checked before reopening it
    waiting: bool = False  # restored at startup, starts once the models and people are loaded
    alert_hours: AlertHours | None = None  # None: always (see watch/hours.py)


class OrientedSource:
    """Wraps a live source and flips each frame as the operator set it (changes apply live)."""

    def __init__(self, inner: LiveSource, state: SourceState):
        self.inner, self.state = inner, state
        self.source_id = inner.source_id

    def frames(self) -> Iterator[Frame]:
        for frame in self.inner.frames():
            code = orientation_code(self.state.mirror, self.state.rotate180)
            yield frame if code is None else replace(frame, image=cv2.flip(frame.image, code))

    def close(self) -> None:
        self.inner.close()


def orientation_code(mirror: bool, rotate180: bool) -> int | None:
    """cv2.flip code: 1 = left-right, -1 = rotate 180°, 0 = both (= upside down only)."""
    if mirror and rotate180:
        return 0
    if rotate180:
        return -1
    return 1 if mirror else None


@dataclass
class ScanJob:
    id: str
    template_id: str
    label: str
    recording_ids: list[str]
    operator: str
    status: str = "queued"
    # Stopped: the photo's face was changed or the photo deleted. Nothing more is published
    # or logged, so its result is never shown as if it were for the new face.
    cancelled: bool = False  # queued | indexing | searching | done | failed
    progress: float = 0.0
    current: str = ""
    faces_checked: int = 0
    faces_unclear: int = 0
    result: SearchResult | None = None
    error: str = ""
    started_at: str = field(default_factory=now)
    recording_of: dict[str, str] = field(default_factory=dict)  # file name → recording id
    sources: dict[str, Path] = field(default_factory=dict)  # source_id -> video path
    # A search with a photo belongs to the session that started it: only it sees the job.
    private_to: str | None = None


class Runtime:
    def __init__(self, settings: Settings):
        use_private_umask()  # every file saved from now on is private from the start
        make_data_private(settings)  # and so is everything saved before
        self.settings = settings = with_saved_choices(settings)  # the Settings page's
        self.db = Database(settings.paths.resolve(settings.paths.database))
        self.bus = EventBus()
        self.watchlist = Watchlist()
        self.describer = ColourAttributes()
        self.sources: dict[str, SourceState] = {}
        self.scans: dict[str, ScanJob] = {}
        self.quick_scans: dict[str, QuickScan] = {}
        self._names: dict[str, str] = {}  # the live view's labels; see _subject_names
        self._names_seen = -1
        # Search photos: never on the watchlist, so live cameras never look for them.
        self.photo_searches = PhotoSearches(
            self.data_dir / SEARCH_PHOTOS,
            session_alive=lambda session: (
                self.db.session_account(session, time.time(), use=False) is not None
            ),
        )
        self.photo_searches.start_up()  # none from an earlier run is valid now
        self._engine: LockedEngine | None = None
        self._engine_lock = threading.Lock()
        self.face_crops = FaceCrops(self._find_faces)
        # One change at a time to the face data that is saved or watched for: adding,
        # changing or removing a person's photos, removing a person, re-arming everyone, and
        # starting or ending a quick look. So a removed face is never put back by a change
        # that was half-way when it was removed.
        self._photo_lock = threading.Lock()
        self._alert_lock = threading.Lock()
        # Saving a sighting from a camera and discarding one hold this, so a discarded sighting
        # is never written again (see LiveWatch). Discarded ones are remembered until restart.
        self._sighting_lock = threading.RLock()
        self._discarded: set[str] = set()
        self.closing = threading.Event()  # set on shutdown so open streams end
        # Camera and warm-up threads, which shutdown waits for (none may start once closing).
        self._threads: list[threading.Thread] = []
        self._threads_lock = threading.Lock()
        # Never reuse a number that already has an evidence folder (e.g. after a new database).
        self._next_alert = next_free_alert_number(self.evidence_root, self.db.next_alert_number())
        self.started_at = time.time()  # quick-scan photos older than this are leftovers
        self.cleanup: PeriodicCleanup | None = None
        self.addresses = AddressBook(self.data_dir)
        self._in_use = hold_data_folder(self.data_dir)  # a restore waits until we stop
        self.backups = Backups(settings, self.db.snapshot, SCHEMA_VERSION, self.db.log)
        self.pages = OpenPages()
        self.restore_cameras()

    # Paths ------------------------------------------------------------------------

    @property
    def data_dir(self) -> Path:
        return self.settings.paths.resolve(self.settings.paths.data_dir)

    @property
    def evidence_root(self) -> Path:
        return self.data_dir / "evidence"

    # Models and matching ----------------------------------------------------------

    @property
    def engine(self) -> LockedEngine:
        with self._engine_lock:
            if self._engine is None:
                self._engine = LockedEngine(FaceEngine(self.settings))
            return self._engine

    def _find_faces(self, image: np.ndarray) -> list:
        engine = self.engine  # its lock is let go before the faces are looked for
        return engine.find_faces(image)

    def warm_up(self) -> None:
        """Load models and arm the watchlist in the background at startup."""

        def run() -> None:
            try:
                self.rearm()
            except Exception as error:  # noqa: BLE001 — report any load failure to the UI
                self.bus.publish("system", status="error", error=str(error))
                for state in self._take_waiting():
                    self._set_status(state, "offline", f"The app couldn't get ready: {error}")
                return
            self.bus.publish("system", status="ready")
            if self.closing.is_set():  # shutting down: start no camera
                return
            for state in self._take_waiting():
                self._start(state)

        self._spawn(run)

    def _spawn(self, target, *args) -> bool:
        """Start a thread that shutdown waits for. None starts once shutdown has begun."""
        with self._threads_lock:
            if self.closing.is_set():
                return False
            self._threads = [t for t in self._threads if t.is_alive()]
            thread = threading.Thread(target=target, args=args, daemon=True)
            self._threads.append(thread)
            thread.start()
            return True

    @property
    def threshold(self) -> ThresholdInfo:
        return threshold_for(self.settings)

    def rearm(self) -> None:
        """Arm every subject (and live quick scans) for the current model."""
        engine = self.engine
        with self._photo_lock:  # nobody is removed (or changed) half-way through
            self.watchlist.clear()
            for subject in self.db.list_subjects():
                self.watchlist.arm(template_for(subject, engine, self.db, self.settings))
            for quick in list(self.quick_scans.values()):
                self.watchlist.arm(quick.template)

    def update_settings(
        self,
        model: str | None,
        target_fpir: float | None,
        gate: float | None,
        confirmed_days: int | None = None,
    ) -> None:
        storage = self.settings.storage
        if confirmed_days is not None and confirmed_days != storage.evidence_retention_days:
            storage = storage.model_copy(update={"evidence_retention_days": confirmed_days})
        rec = self.settings.recognition
        changes = {}
        if model and model != rec.model:
            changes["model"] = model
        if gate is not None and gate != rec.quality_gate:
            changes["quality_gate"] = gate
        matching = self.settings.matching
        if target_fpir is not None and target_fpir != matching.target_fpir:
            matching = matching.model_copy(update={"target_fpir": target_fpir})
        matching_changed = matching != self.settings.matching
        self.settings = self.settings.model_copy(
            update={
                "recognition": rec.model_copy(update=changes),
                "matching": matching,
                "storage": storage,
            }
        )
        save_choices(self.settings)  # so the change lasts after a restart
        if "model" in changes or "quality_gate" in changes:
            with self._engine_lock:
                self._engine = None
            if "model" in changes:
                with self._photo_lock:
                    for quick in list(self.quick_scans.values()):  # the old model's templates
                        self.watchlist.disarm(quick.id)
                        self.quick_scans.pop(quick.id)
                        self.face_crops.forget(quick.id)
            self.rearm()
        # Scores of different models are not comparable: a new model starts a fresh alert
        # history. Other changes keep each source's cooldown. How long pictures are kept
        # doesn't change what the cameras do.
        if changes or matching_changed:
            self._restart_sources(keep_alerts="model" not in changes)
        self.bus.publish("settings", **self.settings_payload())

    def settings_payload(self) -> dict:
        info = self.threshold
        return {
            "model": self.settings.recognition.model,
            "target_fpir": self.settings.matching.target_fpir,
            "quality_gate": self.settings.recognition.quality_gate,
            "threshold": info.value,
            "threshold_source": info.source,
            "device": self.settings.device,
            "upgrade_copy_days": self.settings.storage.upgrade_copy_retention_days,
            "confirmed_days": self.settings.storage.evidence_retention_days,
            "rejected_days": self.settings.storage.rejected_retention_days,
            "unanswered_days": self.settings.storage.unanswered_retention_days,
            "warning_days": self.settings.storage.deletion_warning_days,
        }

    # Subjects -------------------------------------------------------------------------

    def enrol(
        self,
        photo: Path,
        name: str,
        operator: str,
        alias: str,
        notes: str,
        tags: list[str],
        *,
        consent: bool,
    ) -> Subject:
        if consent is not True:  # before the models are touched
            raise ConsentRequiredError()
        engine = self.engine
        with self._photo_lock:  # not removed between being saved and being watched for
            subject, template = enrol_subject(
                engine, self.db, self.settings, [photo], name, operator, alias, notes, tags,
                consent=consent,
            )  # fmt: skip
            self.watchlist.arm(template)
        self.bus.publish("subject", action="added", id=subject.id)
        return subject

    def update_subject(self, subject_id: str, operator: str, **changes: object) -> Subject:
        """Edit a person's details. The log names the fields that changed, never the values."""
        name = changes.get("name")
        if name is not None and not str(name).strip():
            raise ValueError("The name can't be empty.")
        changed = self.db.update_subject(subject_id, **changes)
        if changed:
            self.db.log(operator, "Edit subject", subject_id, f"Changed {', '.join(changed)}")
            self.bus.publish("subject", action="updated", id=subject_id)
        subject = self.db.get_subject(subject_id)
        assert subject is not None
        return subject

    def record_consent(self, subject_id: str, operator: str) -> Subject:
        subject = self.db.record_consent(subject_id, operator)
        self.db.log(operator, "Record consent", subject_id, "Consent recorded")
        self.bus.publish("subject", action="updated", id=subject_id)
        return subject

    def delete_subject(self, subject_id: str, operator: str) -> None:
        """Delete the person's photos first and check they are gone; only then the person.

        If a photo can't be deleted, the person stays saved and watched for, the failure is
        logged, and PhotoDeleteError says so in plain words (the removal can be tried again).
        The whole removal holds the photo lock, so a photo change that is half-way can't put
        their face data back afterwards: it either finishes first or finds them gone.
        """
        with self._photo_lock:
            subject = self.db.get_subject(subject_id)
            if subject is None:
                raise KeyError(subject_id)
            folder = self.data_dir / "subjects" / subject_id
            if not delete_files(folder, [Path(p) for p in subject.photos]):
                logger.warning("Could not delete the saved photos of %s", subject_id)
                self.db.log(
                    operator, "Delete subject failed", subject_id, "Saved photos not deleted"
                )
                raise PhotoDeleteError(
                    f"Couldn't delete the saved photos of {subject.name}, so they are still on "
                    "the list and the cameras still look for them. Try again. If this keeps "
                    "happening, check that SightTrack's data folder can be changed."
                )
            self.watchlist.disarm(subject_id)
            self.db.delete_subject(subject_id)
            self.face_crops.forget(subject_id)
            self.db.log(operator, "Delete subject", subject_id, "Removed with reference photos")
        self.bus.publish("subject", action="deleted", id=subject_id)

    def add_photo(self, subject_id: str, upload: Path, operator: str, confirmed: bool) -> Subject:
        """Add a photo of a person who has consent recorded (5 at most).

        The photo must show exactly one face. If that face isn't a match for the person's
        saved photos, PhotoCheckNeededError asks to confirm first. The new face data is
        built from all the photos before anything is saved; the photo, the face data and
        the log entry are then saved in one step. Until then, and if anything fails, the
        person, photos and matching stay exactly as they were (they are watched for all
        along, with the face data they had).
        """
        with self._photo_lock:
            subject = self.db.get_subject(subject_id)
            if subject is None:
                raise KeyError(subject_id)
            if not subject.consent_by:
                raise ConsentRequiredError()
            if len(subject.photos) >= MAX_PHOTOS:
                raise PhotoRefusedError(
                    f"{subject.name} already has {MAX_PHOTOS} photos, the most a person can "
                    "have. Remove one before adding another."
                )
            image = load_image(upload)
            engine = self.engine
            faces = engine.detector.detect(image)
            if not faces:
                raise PhotoRefusedError(
                    "No face was found in this photo. Use a clear photo of their face."
                )
            if len(faces) > 1:
                raise PhotoRefusedError(
                    f"This photo has {len(faces)} faces. Use a photo with only "
                    f"{subject.name} in it."
                )
            k = self.settings.recognition.enrolment_views
            current = template_for(subject, engine, self.db, self.settings)
            new, _ = build_template(engine, [image], 1, "photo-check", engine.model_name)
            different = float(np.dot(new.vector, current.vector)) < self.threshold.value
            if different and not confirmed:
                raise PhotoCheckNeededError(
                    f"This face may be someone else: it isn’t a match for the saved "
                    f"photos of {subject.name}. Add it only if you’re sure it’s them."
                )
            images = [load_image(Path(p)) for p in subject.photos] + [image]
            template, quality = build_template(engine, images, k, subject.id, engine.model_name)

            folder = self.data_dir / "subjects" / subject.id
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"photo-{uuid.uuid4().hex[:12]}{upload.suffix.lower() or '.jpg'}"
            try:
                shutil.copyfile(upload, target)
                note = " · added although it may be someone else" if different else ""
                self.db.add_photo(
                    subject.id, target, operator, template, quality,
                    f"Photo {{id}} added · {len(images)} photos{note}",
                )  # fmt: skip
            except BaseException:
                target.unlink(missing_ok=True)  # nothing saved: no stray file either
                raise
            self.watchlist.arm(template)  # replaces the old face data in one step
            self.face_crops.forget(subject_id)
        self.bus.publish("subject", action="updated", id=subject_id)
        updated = self.db.get_subject(subject_id)
        assert updated is not None
        return updated

    def remove_photo(self, subject_id: str, photo_id: int, operator: str) -> Subject:
        """Remove one photo; a person keeps at least one.

        The face data is rebuilt from the other photos first. The file is deleted and checked
        before the change is saved: if it is still there, nothing changes, the failure is
        logged and PhotoDeleteError says so in plain words.
        """
        with self._photo_lock:
            subject = self.db.get_subject(subject_id)
            if subject is None:
                raise KeyError(subject_id)
            photos = subject.photo_list
            if not any(p.id == photo_id for p in photos):
                raise KeyError(photo_id)
            if len(photos) <= 1:
                raise PhotoRefusedError(
                    "A person needs at least one photo, so the last one can’t be removed. To "
                    f"stop looking for {subject.name}, remove them instead."
                )
            left = [p for p in photos if p.id != photo_id]
            engine = self.engine
            template, quality = build_template(
                engine, [load_image(Path(p.path)) for p in left],
                self.settings.recognition.enrolment_views, subject.id, engine.model_name,
            )  # fmt: skip

            def delete(path: Path) -> None:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
                if path.exists():
                    raise PhotoDeleteError(
                        f"Couldn’t delete this photo of {subject.name}, so it was kept and "
                        "nothing changed. Try again. If this keeps happening, check that "
                        "SightTrack’s data folder can be changed."
                    )

            try:
                self.db.remove_photo(
                    subject.id, photo_id, operator, template, quality,
                    f"Photo {photo_id} removed · {len(left)} photos left", delete,
                )  # fmt: skip
            except LastPhotoError:
                raise PhotoRefusedError("A person needs at least one photo.") from None
            except PhotoDeleteError:
                logger.warning("Could not delete photo %s of %s", photo_id, subject_id)
                self.db.log(operator, "Remove photo failed", subject_id, f"Photo {photo_id} kept")
                raise
            self.watchlist.arm(template)
            self.face_crops.forget(subject_id)
        self.bus.publish("subject", action="updated", id=subject_id)
        updated = self.db.get_subject(subject_id)
        assert updated is not None
        return updated

    def set_main_photo(self, subject_id: str, photo_id: int, operator: str) -> Subject:
        """The photo shown for the person. Matching uses all their photos either way."""
        self.db.set_main_photo(subject_id, photo_id, operator)
        self.face_crops.forget(subject_id)
        self.bus.publish("subject", action="updated", id=subject_id)
        updated = self.db.get_subject(subject_id)
        assert updated is not None
        return updated

    def subject_face(self, subject_id: str) -> bytes | None:
        """The person's main photo cropped around its face; None unless it shows exactly one.
        KeyError if the person or the photo is gone."""

        def main_photo() -> tuple[object, Path] | None:
            photos = self.db.list_photos(subject_id)
            return (photos[0].id, Path(photos[0].path)) if photos else None

        return self.face_crops.get(subject_id, main_photo)

    def quick_scan_face(self, qs_id: str) -> bytes | None:
        """The same for a quick look photo, while the quick look lasts."""

        def photo() -> tuple[object, Path] | None:
            quick = self.quick_scans.get(qs_id)
            return (qs_id, quick.photo) if quick else None

        return self.face_crops.get(qs_id, photo)

    def analyze_photo(self, photo: Path) -> dict:
        """Faces in a reference photo with a quality breakdown (Add Subject, step 2)."""
        from spyderweb.perception.quality import FULL_SHARPNESS, FULL_SIZE_INTEROCULAR_PX, sharpness

        image = load_image(photo)
        faces = self.engine.detector.detect(image)
        h, w = image.shape[:2]
        result = []
        for f in sorted(faces, key=lambda f: f.area, reverse=True):
            result.append(
                {
                    "bbox": [f.bbox[0] / w, f.bbox[1] / h, f.bbox[2] / w, f.bbox[3] / h],
                    "landmarks": [[x / w, y / h] for x, y in f.landmarks.tolist()],
                    "quality": round(f.quality, 3),
                    "breakdown": {
                        "detection": round(f.det_score, 3),
                        "face_size": round(min(f.interocular_px / FULL_SIZE_INTEROCULAR_PX, 1), 3),
                        "sharpness": round(min(sharpness(f.crop) / FULL_SHARPNESS, 1), 3),
                    },
                }
            )
        return {"width": w, "height": h, "faces": result}

    # Quick scan ---------------------------------------------------------------------

    def quick_scan(self, photo: Path, operator: str) -> QuickScan:
        engine = self.engine
        qs_id = f"QS-{uuid.uuid4().hex[:6].upper()}"
        template, quality = build_template(
            engine, [load_image(photo)], self.settings.recognition.enrolment_views, qs_id,
            engine.model_name,
        )  # fmt: skip
        folder = self.data_dir / "quickscans"
        folder.mkdir(parents=True, exist_ok=True)
        stored = folder / f"{qs_id}{photo.suffix.lower() or '.jpg'}"
        shutil.copyfile(photo, stored)
        quick = QuickScan(qs_id, template, stored, quality, now(), operator)
        with self._photo_lock:  # a re-arm running now can't miss it
            self.quick_scans[qs_id] = quick
            self.watchlist.arm(template)
        online = [s.id for s in self.sources.values() if s.status == "online"]
        self.db.log(
            operator,
            "Quick scan",
            "(unsaved photo)",
            f"Live watch armed · {', '.join(online) or 'no live sources'}",
        )
        self.bus.publish("quickscan", action="armed", id=qs_id)
        return quick

    def discard_quick_scan(self, qs_id: str, operator: str) -> None:
        """Delete the quick look photo first; only once it is gone stop looking for the face.

        If it can't be deleted, the quick look keeps going, the failure is logged, and
        PhotoDeleteError says so in plain words.
        """
        quick = self.quick_scans.get(qs_id)
        if quick is None:
            return
        with contextlib.suppress(OSError):
            quick.photo.unlink(missing_ok=True)
        if quick.photo.exists():
            logger.warning("Could not delete the quick look photo %s", qs_id)
            self.db.log(operator, "Quick scan", "(unsaved photo)", f"{qs_id} photo not deleted")
            raise PhotoDeleteError(
                "Couldn't delete the quick look photo, so the cameras are still looking for "
                "this face. Try again. If this keeps happening, check that SightTrack's data "
                "folder can be changed."
            )
        with self._photo_lock:  # a re-arm running now can't put it back
            self.quick_scans.pop(qs_id, None)
            self.face_crops.forget(qs_id)
            self.watchlist.disarm(qs_id)
        self.db.log(
            operator, "Quick scan", "(unsaved photo)", f"{qs_id} discarded · live watch disarmed"
        )
        self.bus.publish("quickscan", action="discarded", id=qs_id)

    def save_quick_scan(
        self,
        qs_id: str,
        name: str,
        operator: str,
        alias: str,
        notes: str,
        tags: list[str],
        *,
        consent: bool,
    ) -> tuple[Subject, str]:
        """Save the quick look as a person, then end it. Returns the person and, if the quick
        look photo couldn't be deleted, why (the person is saved; the quick look goes on)."""
        quick = self.quick_scans[qs_id]
        subject = self.enrol(quick.photo, name, operator, alias, notes, tags, consent=consent)
        try:
            self.discard_quick_scan(qs_id, operator)
        except PhotoDeleteError as error:
            return subject, str(error)
        return subject, ""

    # Recordings and retrospective scans ---------------------------------------------

    def add_recording(self, path: Path, name: str, camera: str):
        info = video_info(path)
        return self.db.add_recording(path, name, camera, info.duration_s)

    def rename_recording(self, recording_id: str, name: str, operator: str) -> Recording:
        """Change the name shown for a video, never its file. Plain-words ValueError for an
        empty or too long name; KeyError if there is no such video."""
        recording = self.db.get_recording(recording_id)
        if recording is None:
            raise KeyError(recording_id)
        name = " ".join(name.split())
        if not name:
            raise ValueError("The name can't be empty.")
        if len(name) > RECORDING_NAME_MAX:
            raise ValueError(f"The name can be at most {RECORDING_NAME_MAX} characters.")
        if name == recording.name:
            return recording
        self.db.rename_recording(recording_id, name)
        self.db.log(
            operator, "Rename recording", "—", f"{recording.id} · {recording.name} → {name}"
        )
        self.bus.publish("recording", action="renamed", id=recording_id)
        return self.db.get_recording(recording_id)  # type: ignore[return-value]

    def delete_recording(self, recording_id: str, operator: str) -> None:
        """Forget a recording: stop its replays, drop its face indexes, delete our copy.

        Only videos uploaded through the UI (copied into data/recordings) are deleted from
        disk; a file registered from elsewhere (CLI add-recording) is left untouched.
        """
        recording = self.db.get_recording(recording_id)
        if recording is None:
            raise KeyError(recording_id)
        path = Path(recording.path)
        for source_id, state in list(self.sources.items()):
            if state.kind == "replay" and Path(state.spec) == path:
                self.remove_source(source_id, forget=True)
        if path.exists():
            cache_dir = self.settings.paths.resolve(self.settings.paths.index_cache_dir)
            with index_cache_lock(cache_dir, exclusive=True):  # wait for searches using them
                for index in cache_dir.glob(f"{file_fingerprint(path)}_*"):
                    shutil.rmtree(index, ignore_errors=True)
            if path.parent.resolve() == (self.data_dir / "recordings").resolve():
                path.unlink(missing_ok=True)
        self.db.delete_recording(recording_id)
        self.db.log(operator, "Delete recording", "—", f"{recording.id} · {recording.name}")

    def template_by_id(self, template_id: str, session: str | None = None) -> tuple[Template, str]:
        if template_id.startswith("PS-"):
            return self._search_template(template_id, session), "(photo)"
        if template_id in self.quick_scans:
            return self.quick_scans[template_id].template, "(unsaved photo)"
        engine = self.engine
        with self._photo_lock:  # may save face data: never for someone being removed
            subject = self.db.get_subject(template_id)
            if subject is None:
                raise KeyError(template_id)
            template = template_for(subject, engine, self.db, self.settings)
        return template, f"{subject.id} · {subject.name}"

    def start_scan(
        self, template_id: str, recording_ids: list[str], operator: str, session: str | None = None
    ) -> ScanJob:
        recordings = [self.db.get_recording(r) for r in recording_ids]
        if not recordings or any(r is None for r in recordings):
            raise KeyError("unknown recording")
        _, label = self.template_by_id(template_id, session)
        job = ScanJob(uuid.uuid4().hex[:10], template_id, label, recording_ids, operator)
        if template_id.startswith("PS-"):
            job.private_to = session
        job.sources = {Path(r.path).name: Path(r.path) for r in recordings}
        job.recording_of = {Path(r.path).name: r.id for r in recordings}
        self.scans[job.id] = job
        threading.Thread(target=self._run_scan, args=(job,), daemon=True).start()
        return job

    def _run_scan(self, job: ScanJob) -> None:
        try:
            template, _ = self.template_by_id(job.template_id, job.private_to)
            indexes = []
            paths = list(job.sources.values())
            last = 0.0
            for i, path in enumerate(paths):
                if job.cancelled:
                    return
                job.status, job.current = "indexing", path.name

                def progress(fraction: float, i=i) -> None:
                    nonlocal last
                    job.progress = (i + fraction) / len(paths)
                    if time.monotonic() - last > 0.3:
                        last = time.monotonic()
                        self._publish_scan(job)

                index, stats = load_or_index(self.engine, path, self.settings, progress)
                job.faces_checked += len(index)
                job.faces_unclear += stats.faces_rejected
                indexes.append(index)
            if job.cancelled:
                return
            job.status = "searching"
            info = self.threshold
            job.result = search_tracks(
                indexes, template, info.value, self.settings.matching.top_r,
                self.settings.matching.target_fpir,
            )  # fmt: skip
            if job.cancelled:
                return
            job.status, job.progress = "done", 1.0
            result = job.result
            outcome = outcome_summary(result)
            names = ", ".join(self._video_name(job, name) for name in job.sources)
            if job.private_to:  # a photo was used: the log holds neither it nor a name
                self.db.log(job.operator, "Search with a photo", "—", f"{names} · {outcome}")
            else:
                self.db.log(job.operator, "Search", job.template_id, f"{names} · {outcome}")
        except Exception as error:  # noqa: BLE001 — surface any failure to the UI
            job.status, job.error = "failed", str(error)
        self._publish_scan(job)

    def _video_name(self, job: ScanJob, file_name: str) -> str:
        """The name shown for a searched video now; its file name if it has since gone."""
        recording = self.db.get_recording(job.recording_of.get(file_name, ""))
        return recording.name if recording else file_name

    def _publish_scan(self, job: ScanJob) -> None:
        """Progress and results go to every page, except a photo search's: only its own."""
        if job.cancelled:
            return
        self.bus.publish("scan", only_session=job.private_to, **self.scan_payload(job))

    def scan_for(self, scan_id: str, session: str | None) -> ScanJob | None:
        """A search's job, if this session may see it."""
        job = self.scans.get(scan_id)
        if job is None or (job.private_to is not None and job.private_to != session):
            return None
        return job

    # Searching with a photo ------------------------------------------------------------

    def start_photo_search(
        self, photo: Path, session: str, upload_key: str | None = None
    ) -> PhotoSearch:
        """Find the faces in a photo to search videos with. Refuses a photo with no face
        (NoFaceError). With one face it is chosen; with several the person picks one.
        Raises SearchNotKeptError if the session ended or the page cancelled the upload."""
        image = load_image(photo)
        faces = sorted(self.engine.detector.detect(image), key=lambda f: f.area, reverse=True)
        if not faces:
            raise NoFaceError(
                "No face found in this photo. Choose one where the face is clear and turned "
                "towards the camera."
            )
        h, w = image.shape[:2]
        found = [
            SearchFace(
                (f.bbox[0] / w, f.bbox[1] / h, f.bbox[2] / w, f.bbox[3] / h),
                f.landmarks.tolist(),
            )
            for f in faces
        ]
        self._drop_photo_scans(self.photo_searches.forget_session(session))
        search = self.photo_searches.add(session, photo, w, h, found, upload_key)
        if len(found) == 1:
            self.choose_search_face(search.id, session, 0)
        return search

    def choose_search_face(self, search_id: str, session: str, face: int) -> PhotoSearch:
        search = self.photo_searches.get(search_id, session)
        if search is None:
            raise KeyError(search_id)
        if not 0 <= face < len(search.faces):
            raise IndexError(face)
        if search.face is not None and search.face != face:
            self._drop_photo_scans([search_id])  # the old face's searches and results go
        search.face = face
        search.template = None
        self._search_template(search_id, session)
        return search

    def _search_template(self, search_id: str, session: str | None) -> Template:
        """The chosen face's data: built when needed (also again for a new model). Never
        put on the watchlist."""
        search = self.photo_searches.get(search_id, session)
        if search is None or search.face is None:
            raise KeyError(search_id)
        engine = self.engine
        if search.template is None or search.template.model_name != engine.model_name:
            landmarks = np.array(search.faces[search.face].landmarks, dtype=np.float32)
            search.template = template_from_face(
                engine, load_image(search.photo), landmarks,
                self.settings.recognition.enrolment_views, search.id, engine.model_name,
            )  # fmt: skip
        return search.template

    def end_photo_search(self, search_id: str, session: str | None) -> bool:
        """Delete a search photo and its face data (picked someone else, or left the page).
        Only its own session can. Returns whether the photo file is gone."""
        if self.photo_searches.get(search_id, session) is None:
            return True
        gone = self.photo_searches.forget(search_id)
        self._drop_photo_scans([search_id])
        return gone

    def cancel_photo_upload(self, session: str, upload_key: str) -> bool:
        """The page that was uploading this photo has gone: never keep its search."""
        before = self.photo_searches.ids()
        gone = self.photo_searches.cancel_upload(session, upload_key)
        self._drop_photo_scans(list(before - self.photo_searches.ids()))
        return gone

    def end_session_searches(self, session: str) -> None:
        """Signing out deletes that session's search photos and results."""
        self._drop_photo_scans(self.photo_searches.forget_session(session))

    def expire_photo_searches(self) -> None:
        self._drop_photo_scans(self.photo_searches.expire())

    def _drop_photo_scans(self, search_ids: list[str]) -> None:
        for job_id, job in list(self.scans.items()):
            if job.template_id in search_ids:
                job.cancelled = True
                self.scans.pop(job_id, None)

    def scan_payload(self, job: ScanJob) -> dict:
        result = job.result
        payload = {
            "id": job.id,
            "template_id": job.template_id,
            "label": job.label,
            "recording_ids": job.recording_ids,
            "status": job.status,
            "progress": round(job.progress, 3),
            "current": job.current,
            "faces_checked": job.faces_checked,
            "faces_unclear": job.faces_unclear,
            "error": job.error,
            "result": None,
        }
        if result is not None:
            durations = {name: video_info(path).duration_s for name, path in job.sources.items()}

            def position(video: str, time_s: float) -> float:
                return round(time_s / max(durations.get(video, 1), 1e-6), 4)

            payload["result"] = {
                "threshold": result.threshold,
                "target_fpir": result.target_fpir,
                "faces_searched": result.faces_searched,
                # Rounded like each match's score, so the two always read the same.
                "best_score": None if result.best_score is None else round(result.best_score, 4),
                "limit": result.limit,  # appearances shown at first; the rest on "Show more"
                "candidates": [
                    {
                        "rank": c.rank,
                        "score": round(c.score, 4),
                        "quality": round(c.quality, 3),
                        "video": c.source_id,
                        "recording_id": job.recording_of.get(c.source_id, ""),
                        "time_s": round(c.best_timestamp_s, 2),
                        "position": position(c.source_id, c.best_timestamp_s),
                        "track_id": c.track_id,
                    }
                    for c in result.candidates
                ],
                # One card each: matches in a video less than 5 s apart, best score first.
                # All of them: the page shows `limit` at first.
                "appearances": [
                    {
                        "video": a.source_id,
                        "recording_id": job.recording_of.get(a.source_id, ""),
                        "start_s": round(a.start_s, 2),
                        "end_s": round(a.end_s, 2),
                        "start_position": position(a.source_id, a.start_s),
                        "end_position": position(a.source_id, a.end_s),
                        "best_rank": a.best.rank,
                        "score": round(a.best.score, 4),
                        "ranks": [c.rank for c in a.members],
                    }
                    for a in group_appearances(result.candidates)
                ],
            }
        return payload

    def candidate_crop(self, job_id: str, rank: int) -> bytes:
        import cv2

        job = self.scans[job_id]
        candidate = next(c for c in job.result.candidates if c.rank == rank)
        capture = cv2.VideoCapture(str(job.sources[candidate.source_id]))
        capture.set(cv2.CAP_PROP_POS_FRAMES, candidate.best_frame_index)
        ok, frame = capture.read()
        capture.release()
        if not ok:
            raise KeyError("frame not readable")
        x1, y1, x2, y2 = candidate.bbox
        mx, my = (x2 - x1) // 2, (y2 - y1) // 2
        crop = frame[max(0, y1 - my) : y2 + my, max(0, x1 - mx) : x2 + mx]
        return to_jpeg(crop, max_width=320)

    # Live sources ---------------------------------------------------------------------

    def restore_cameras(self) -> None:
        """Bring back the saved cameras (at startup). They start once the models are loaded.

        Recorded videos played as cameras do not come back; their saved name stays for
        their old sightings. A camera an owner turned off stays off, and so does every camera
        that doesn't keep watching when SightTrack is closed (this computer's, unless an owner
        changed that): none of those is ever opened here.
        """
        for camera in self.db.list_cameras():
            if camera.kind == "replay":
                self.db.remove_camera(camera.id)
                continue
            if camera.kind == "live":
                spec = camera.device or ""
            else:
                spec = self.addresses.get(camera.id) or ""  # missing: "Add this camera again"
            state = SourceState(camera.id, camera.name, camera.kind, spec)
            state.mirror, state.rotate180 = camera.mirror, camera.rotate180
            state.offline_since, state.device_name = camera.offline_since, camera.device_name
            state.alert_hours = load_hours(camera.alert_hours)
            state.keep_watching = camera.keep_watching
            if camera.stopped:
                state.stopped_by_operator = True
                state.off = STOPPED_BY_OPERATOR
            elif not camera.keep_watching:
                state.off = STARTS_WHEN_TURNED_ON
            if state.off:
                state.status, state.error, state.offline_since = "off", state.off, None
            else:
                state.waiting = True  # "connecting" until the models and people are loaded
            self.sources[camera.id] = state

    def _take_waiting(self) -> list[SourceState]:
        waiting = [s for s in self.sources.values() if s.waiting]
        for state in waiting:
            state.waiting = False
        return waiting

    def add_source(
        self,
        kind: str,
        spec: str,
        name: str,
        operator: str = SYSTEM_OPERATOR,
        device_name: str | None = None,
    ) -> SourceState:
        camera = self.db.add_camera(
            kind, name or "Camera", operator,
            device=spec if kind == "live" else None, device_name=device_name,
        )  # fmt: skip
        if kind == "network":
            try:
                self.addresses.set(camera.id, spec)
            except OSError:
                self.db.remove_camera(camera.id)
                raise
        state = SourceState(camera.id, name or camera.id, kind, spec, device_name=device_name)
        state.keep_watching = camera.keep_watching
        self.sources[camera.id] = state
        self._spawn(self._run_source, state)
        return state

    def remove_source(self, source_id: str, forget: bool = False) -> None:
        """Stop a source. Only `forget` (the user removing the camera) deletes the saved camera
        and its address; shutdown, reconnecting and settings changes keep them."""
        state = self.sources.pop(source_id, None)
        if state:
            state.stop.set()
            if state.watch:
                state.watch.stop()
            self.bus.publish("source", **self.source_payload(state, status="stopped"))
        if forget:
            self.db.remove_camera(source_id)
            self.addresses.forget(source_id)

    def rename_source(self, source_id: str, name: str) -> SourceState:
        name = name.strip()
        if not name:
            raise ValueError("The name can't be empty.")
        state = self.sources[source_id]
        state.name = name
        self.db.update_camera(source_id, name=name)
        self.bus.publish("source", **self.source_payload(state))
        return state

    def set_alert_hours(self, source_id: str, raw: object) -> tuple[SourceState, bool]:
        """Change when the camera's new sightings ring. Plain-words ValueError if the hours
        aren't valid. Returns the camera and whether anything changed. The change applies to
        sightings made from now on; the camera keeps watching either way."""
        hours = parse_hours(raw)
        state = self.sources[source_id]
        if hours == state.alert_hours:
            return state, False
        self.db.update_camera(source_id, alert_hours=hours.to_json() if hours else None)
        state.alert_hours = hours
        self.bus.publish("source", **self.source_payload(state))
        return state, True

    def set_keep_watching(self, source_id: str, keep: bool) -> tuple[SourceState, bool]:
        """Change whether the camera keeps watching when SightTrack is closed. Nothing is
        started or stopped now: a camera that is off stays off until an owner turns it on,
        and one that is on is turned off by the 60-second rule if it no longer keeps
        watching. Returns the camera and whether anything changed."""
        state = self.sources[source_id]
        if state.kind == "replay":
            raise ValueError("A recorded video has no such setting.")
        if state.keep_watching == keep:
            return state, False
        self.db.update_camera(source_id, keep_watching=keep)
        state.keep_watching = keep
        self.bus.publish("source", **self.source_payload(state))
        return state, True

    def stop_source(self, source_id: str) -> SourceState:
        """An owner turns a camera off (or stops a recorded video). It stays off, also after
        a restart, until an owner turns it on."""
        state = self.sources[source_id]
        state.stopped_by_operator = True
        self.db.update_camera(source_id, stopped=True)
        self._turn_off(state, STOPPED_BY_OPERATOR)
        return state

    def _turn_off(self, state: SourceState, reason: str) -> None:
        """Stop the feed and let go of the camera (its light goes off): the watch closes the
        source, and the source's reader releases the device after its last read."""
        state.off = reason
        state.waiting = False
        state.stop.set()
        if state.watch:
            state.watch.stop()
        self._set_off_status(state)

    def _set_off_status(self, state: SourceState) -> None:
        if state.kind == "replay":
            self._set_status(state, "ended")
            return
        if state.offline_since is not None:  # off isn't offline: no "offline since" later
            state.offline_since = None
            self._save_offline_since(state)
        self._set_status(state, "off", state.off)

    def turn_off_unwatched(self) -> list[SourceState]:
        """The 60-second rule: when nobody has had a signed-in SightTrack page open for
        NOBODY_WATCHING_S, turn off every camera that doesn't keep watching when SightTrack is
        closed. The server checks this itself; a page doesn't have to say goodbye."""
        if self.pages.nobody_for() < NOBODY_WATCHING_S:
            return []
        turned_off = []
        for state in list(self.sources.values()):
            if state.keep_watching or state.off or self.sources.get(state.id) is not state:
                continue
            self._turn_off(state, NOBODY_WATCHING)
            self.db.log(
                SYSTEM_OPERATOR, "Turn camera off", "—",
                f"{state.id} · {state.name} · nobody had SightTrack open for a minute",
            )  # fmt: skip
            turned_off.append(state)
        return turned_off

    def start_page_watch(self) -> None:
        """Check the 60-second rule every PAGE_CHECK_S, in the background, until shutdown."""

        def run() -> None:
            while not self.closing.wait(PAGE_CHECK_S):
                try:
                    self.turn_off_unwatched()
                except Exception:  # keep checking: a camera left on is the thing to avoid
                    logger.exception("Couldn't check whether cameras should be turned off")

        self._spawn(run)

    def reconnect_source(self, source_id: str, keep_alerts: bool = True) -> SourceState:
        """Start a source again (the user's "Turn on", "Reconnect" or "Play again")."""
        old = self.sources[source_id]
        if old.stopped_by_operator:
            self.db.update_camera(source_id, stopped=False)
        self.remove_source(source_id)
        state = SourceState(old.id, old.name, old.kind, old.spec, device_name=old.device_name)
        state.mirror, state.rotate180 = old.mirror, old.rotate180  # keep the operator's flip
        state.keep_watching = old.keep_watching
        state.alert_hours = old.alert_hours
        state.offline_since = old.offline_since  # still offline until a picture arrives
        if keep_alerts:  # keep the cooldown, so a restart does not repeat a recent alert
            state.alerts = old.alerts
        self.sources[old.id] = state
        self._start(state)
        return state

    def orient_source(self, source_id: str, mirror: bool, rotate180: bool) -> SourceState:
        state = self.sources[source_id]
        state.mirror, state.rotate180 = mirror, rotate180
        self.db.update_camera(source_id, mirror=mirror, rotate180=rotate180)
        self.bus.publish("source", **self.source_payload(state))
        return state

    def _restart_sources(self, keep_alerts: bool = True) -> None:
        """After a settings change. Cameras that are off stay off; waiting ones start later."""
        for source_id, state in list(self.sources.items()):
            if state.off or state.waiting:
                if not keep_alerts:
                    state.alerts = None
                continue
            self.reconnect_source(source_id, keep_alerts)

    def _start(self, state: SourceState) -> None:
        if self.closing.is_set():
            return
        reason = self._cannot_start(state)
        if reason:
            self._set_status(state, "offline", reason)
            return
        self._set_status(state, "connecting")
        self._spawn(self._run_source, state)

    def _cannot_start(self, state: SourceState) -> str:
        """Why a saved camera must not be opened, or "" if it may."""
        if state.kind == "network" and not state.spec:
            return ADDRESS_MISSING
        if state.kind == "live" and state.device_name:
            # Only lists the cameras by name; none is switched on to check.
            found = next((d for d in list_cameras() if str(d.index) == state.spec), None)
            if found is None:
                return f"“{state.device_name}” isn't connected to this computer."
            if found.name != state.device_name:
                return (
                    f"A different camera (“{found.name}”) is now connected in place of "
                    f"“{state.device_name}”, so it wasn't switched on. "
                    "To use it, remove this camera and add it again."
                )
        return ""

    def _set_status(self, state: SourceState, status: str, error: str = "") -> None:
        state.status, state.error = status, error
        if status == "offline" and state.offline_since is None:
            state.offline_since = now()
            self._save_offline_since(state)
        self.bus.publish("source", **self.source_payload(state))

    def _save_offline_since(self, state: SourceState) -> None:
        if self.sources.get(state.id) is state:  # not a source already removed
            self.db.update_camera(state.id, offline_since=state.offline_since)

    def _run_source(self, state: SourceState) -> None:
        # Frames arrive at the display rate (smooth video); recognition runs at sample_fps.
        live_cfg = self.settings.live
        fps = max(live_cfg.display_fps, live_cfg.sample_fps)
        while not state.stop.is_set():
            try:
                live = open_source(
                    state.spec, fps, realtime=True, source_id=state.id,
                    stall_timeout_s=live_cfg.stall_timeout_s,
                )  # fmt: skip
            except ValueError as error:
                self._set_status(state, "offline", str(error))
                if state.kind == "replay":  # a missing file will not come back
                    return
                state.stop.wait(RECONNECT_S)
                continue
            if state.stop.is_set():  # stopped while the camera was still opening
                live.close()
                break
            if state.alerts is None:
                state.alerts = AlertManager(
                    self.settings.live.alert_cooldown_s, next_number=self._take_alert_number
                )
            watch = LiveWatch(
                self.engine, self.watchlist, self.db, self.settings,
                on_alert=self._on_alert, on_frame=lambda f, d, s=state: self._on_frame(s, f, d),
                alerts=state.alerts, process_fps=live_cfg.sample_fps,
                on_display=lambda f, d, s=state: self._show(s, f, d),
                # The hours as they are when a sighting is first made (changes apply at once).
                quiet_for=lambda a, s=state: outside_hours(s.alert_hours, a.raised_at),
                record_lock=self._sighting_lock, discarded=self._discarded.__contains__,
            )  # fmt: skip
            state.watch = watch
            if state.stop.is_set():  # turned off before `watch` was there to be stopped
                watch.stop()
            self._set_status(state, "online")
            watch.run(OrientedSource(live, state))
            if state.stop.is_set():
                break
            if state.kind == "replay":  # a recording plays once; "play again" restarts it
                self._set_status(state, "ended")
                return
            self._set_status(state, "offline", "signal lost")  # cameras and streams reconnect
            state.stop.wait(RECONNECT_S)
        if state.off and self.sources.get(state.id) is state:
            self._set_off_status(state)  # the worker may have reported "online" mid-stop

    def _show(self, state: SourceState, frame: Frame, decisions: list[FaceDecision]) -> None:
        """Update the live tile; between analysed frames the latest boxes are redrawn. A
        matching face is labelled "Anna Lee? 71%", with the level this camera matches at."""
        threshold = getattr(state.watch, "threshold", None)
        if threshold is None:  # no watch yet (or a stand-in without one)
            threshold = self.threshold.value
        names = self._subject_names()

        def label(d: FaceDecision) -> str | None:
            if d.match is None:
                return None
            return match_label(d.match.template_id, d.match.score, threshold, names)

        state.latest_jpeg = to_jpeg(annotate(frame.image, decisions, label))
        if state.offline_since is not None:  # a picture arrived: the camera is back
            state.offline_since = None
            self._save_offline_since(state)
            self.bus.publish("source", **self.source_payload(state))

    def _subject_names(self) -> dict[str, str]:
        """Everyone's name by id, for the live view's labels. Read again only after a person
        was added, renamed or removed, never for every picture."""
        changes = self.db.people_changes
        if changes != self._names_seen:
            self._names = {s.id: s.name for s in self.db.list_subjects()}
            self._names_seen = changes
        return self._names

    def _on_frame(self, state: SourceState, frame: Frame, decisions: list[FaceDecision]) -> None:
        """An analysed frame (drawing happens in `_show`, which sees every frame)."""
        h, w = frame.image.shape[:2]
        state.resolution = f"{w}×{h}"
        state.faces_seen += len(decisions)
        state.frames_in_window += 1
        elapsed = time.monotonic() - state.stats_window_start
        if elapsed >= STATS_EVERY_S:
            first_window = state.stats_window_start == 0.0
            state.fps = 0.0 if first_window else round(state.frames_in_window / elapsed, 1)
            state.stats_window_start, state.frames_in_window = time.monotonic(), 0
            self.bus.publish("source", **self.source_payload(state))
        for d in decisions:  # one feed line per new person in view
            if d.track_id in state.announced_tracks:
                continue
            state.announced_tracks.add(d.track_id)
            if d.candidate:
                message, kind = (
                    f"face #{d.track_id} · CANDIDATE MATCH · {d.match.template_id}",
                    "candidate",
                )
            elif d.low_quality:
                message, kind = f"face #{d.track_id} · low quality — skipped", "low"
            else:
                message, kind = f"face #{d.track_id} · no match", "none"
            self.bus.publish("feed", time=now()[11:], camera=state.id, message=message, kind=kind)

    def _on_alert(self, event: AlertEvent, alert: LiveAlert, frame: Frame, face) -> None:
        threshold = self.threshold.value
        attributes = self.describer.describe(frame.image, face.bbox, alert.best_score, threshold)
        folder = self.evidence_root / alert.alert_id
        (folder / "attributes.json").write_text(
            json.dumps([{"label": a.label, "confidence": a.confidence} for a in attributes])
        )
        stored = self.db.get_alert(alert.alert_id)
        if stored:
            self.bus.publish("alert", event=event.value, alert=self.alert_payload(stored))

    # Alerts ---------------------------------------------------------------------------

    def _take_alert_number(self) -> int:
        """One alert-number sequence shared by every source. Each number is saved as it is
        given out, so it is never used again, also when its sighting is discarded."""
        with self._alert_lock:
            number = self.db.take_alert_number(self._next_alert)
            self._next_alert = number + 1
            return number

    def discard_alerts(self, alert_ids: list[str], operator: str) -> dict[str, list[str]]:
        """Discard sightings: delete each one's pictures first and check they are gone; only
        then the sighting itself. One whose pictures can't be deleted is kept, as it was.

        Returns which were discarded, which were kept (pictures not deleted) and which weren't
        there. A camera still updating a discarded sighting writes nothing for it again.
        """
        done: list[str] = []
        kept: list[str] = []
        missing: list[str] = []
        root = self.evidence_root.resolve()
        for alert_id in dict.fromkeys(alert_ids):
            with self._sighting_lock:
                alert = self.db.get_alert(alert_id)
                if alert is None:
                    missing.append(alert_id)
                    continue
                folder = Path(alert.evidence_dir)
                self._discarded.add(alert_id)
                if not folder.resolve().is_relative_to(root) or not delete_files(folder):
                    self._discarded.discard(alert_id)
                    logger.warning("Could not delete the pictures of %s", alert_id)
                    self.db.log(operator, "Discard sighting failed", "—", alert_id)
                    kept.append(alert_id)
                    continue
                self.db.discard_alert(alert_id, operator)
                done.append(alert_id)
        if done:
            self.bus.publish("alerts_discarded", ids=done)
        return {"discarded": done, "kept": kept, "missing": missing}

    def apply_picture_rules(self, now: datetime | None = None) -> GcReport:
        """Delete sighting pictures whose time is up, and start the warning for those in their
        last days. Runs every PICTURE_CHECK_S (and with the daily clean-up)."""
        report = GcReport()
        purge_evidence(self.db, self.evidence_root, self.settings.storage, report, now=now)
        if report.count:
            self.db.log(SYSTEM_OPERATOR, "Clean-up", "—", report.summary())
        self._publish_changed_alerts(report)
        return report

    def _publish_changed_alerts(self, report: GcReport) -> None:
        """Open pages show the warning, or "Not answered", at once."""
        changed = [*report.warned, *(p.name for p in report.removed if p.name.startswith("ALT-"))]
        for alert_id in dict.fromkeys(changed):
            stored = self.db.get_alert(alert_id)
            if stored:
                self.bus.publish("alert", event="updated", alert=self.alert_payload(stored))

    def start_picture_rules(self) -> None:
        def run() -> None:
            while not self.closing.wait(PICTURE_CHECK_S):
                try:
                    self.apply_picture_rules()
                except Exception:  # keep checking
                    logger.exception("Couldn't apply the rules for keeping sighting pictures")

        def search_photos() -> None:  # an hour old: deleted within a minute
            while not self.closing.wait(SEARCH_PHOTO_CHECK_S):
                try:
                    self.expire_photo_searches()
                except Exception:  # keep checking
                    logger.exception("Couldn't delete old search photos")

        self._spawn(run)
        self._spawn(search_photos)

    def alert_payload(self, alert: StoredAlert) -> dict:
        """One sighting, with the appearance estimated from its picture."""
        payload = self.alert_payloads([alert])[0]
        attributes_file = Path(alert.evidence_dir) / "attributes.json"
        payload["attributes"] = (
            json.loads(attributes_file.read_text()) if attributes_file.exists() else []
        )
        return payload

    def alert_payloads(self, alerts: list[StoredAlert]) -> list[dict]:
        """Sightings for a list: names are looked up once and no file is read per sighting,
        so thousands load quickly. The estimated appearance is left out (None): it comes
        with a single sighting."""
        people = {s.id: s.name for s in self.db.list_subjects()}
        # A removed camera keeps its name for its old sightings; a live one may be renamed.
        cameras = {c.id: c.name for c in self.db.list_all_cameras()}
        cameras.update({source_id: s.name for source_id, s in list(self.sources.items())})
        return [
            {
                "id": alert.id,
                "subject_id": alert.subject_id,
                "subject_name": people.get(alert.subject_id, "(unsaved photo)"),
                "source_id": alert.source_id,
                "camera_name": cameras.get(alert.source_id, alert.source_id),
                "raised_at": alert.raised_at,
                "updated_at": alert.updated_at,
                "similarity": round(alert.best_score, 4),
                "quality": round(alert.best_quality, 3),
                "frames_seen": alert.frames_seen,
                "in_view_s": round(alert.in_view_s, 1),
                "status": alert.status,
                "attributes": None,
                "answered_by": alert.answered_by,  # None for older answers: not recorded
                "answered_at": alert.resolved_at,
                "revision": alert.revision,
                "photos_deleted": alert.photos_deleted_at is not None,
                "quiet": alert.quiet,  # outside the camera's alert hours: no sound or bar
                "pictures_delete_on": self._deletion_day(alert),
            }
            for alert in alerts
        ]

    def _deletion_day(self, alert: StoredAlert) -> str | None:
        """When an unanswered sighting's pictures will be deleted, once the app says so."""
        if (
            alert.status not in PENDING_STATUSES
            or alert.photos_deleted_at
            or not alert.delete_warned_at
            or not alert.kept_from
        ):
            return None
        day = deletion_day(alert.kept_from, alert.delete_warned_at, self.settings.storage)
        return day.isoformat(timespec="seconds")

    def decide_alert(
        self, alert_id: str, status: str, note: str, operator: str, revision: int
    ) -> StoredAlert:
        """Answer (or mark "not sure") the sighting as it was at `revision`."""
        verbs = {"confirmed": "Confirm", "rejected": "Reject", "escalated": "Escalate"}
        suffix = f" · note: {note.strip()}" if note.strip() else ""
        return self._change_answer(
            alert_id, status, operator, revision, verbs[status], f"{alert_id} {status}{suffix}"
        )

    def undo_answer(self, alert_id: str, operator: str, revision: int) -> StoredAlert:
        """Put an answered sighting back in To check: only the answer seen at `revision`."""
        alert = self.db.get_alert(alert_id)
        if alert is None:
            raise KeyError(alert_id)
        if not alert.photos_deleted_at and not Path(alert.evidence_dir).exists():
            self.db.mark_photos_deleted(alert_id)  # deleted some other way: same rule
        return self._change_answer(
            alert_id, "unverified", operator, revision, "Undo answer",
            f"{alert_id} {alert.status} → to check",
        )  # fmt: skip

    def _change_answer(
        self, alert_id: str, status: str, operator: str, revision: int, action: str, outcome: str
    ) -> StoredAlert:
        try:
            updated = self.db.change_answer(alert_id, status, operator, revision, action, outcome)
        except PhotosGoneError:
            raise AnswerRefusedError(
                "The pictures of this sighting have been deleted, so the answer can’t be "
                "changed any more."
            ) from None
        except AnswerConflictError:
            current = self.db.get_alert(alert_id)
            latest = ANSWER_WORDS.get(current.status, current.status) if current else "removed"
            who = f" by {current.answered_by}" if current and current.answered_by else ""
            raise AnswerRefusedError(
                "Someone else changed this sighting a moment ago, so your change wasn’t saved. "
                f"It is now {latest}{who}."
            ) from None
        self.bus.publish("alert", event="decided", alert=self.alert_payload(updated))
        return updated

    # Lifecycle -------------------------------------------------------------------------

    def source_payload(self, state: SourceState, status: str | None = None) -> dict:
        return {
            "id": state.id,
            "name": state.name,
            "kind": state.kind,
            "status": status or state.status,
            "error": state.error,
            "resolution": state.resolution,
            "fps": state.fps,
            "faces_seen": state.faces_seen,
            "started_at": state.started_at,
            "mirror": state.mirror,
            "rotate180": state.rotate180,
            "offline_since": state.offline_since,
            "alert_hours": state.alert_hours.as_dict() if state.alert_hours else None,
            "keep_watching": state.keep_watching,
        }

    def start_cleanup(self, wait: Callable[[float], bool] | None = None) -> None:
        """Clean up now and then every `storage.cleanup_interval_hours`, in the background."""
        interval_s = self.settings.storage.cleanup_interval_hours * 3600
        self.cleanup = PeriodicCleanup(
            lambda startup: self.run_cleanup(startup), interval_s, wait=wait
        )
        self.cleanup.start()

    def run_cleanup(self, startup: bool = False) -> GcReport:
        """The `spyderweb gc` rules; at server startup also the leftover quick-scan photos.

        Orphan evidence folders (no alert row) are never deleted here: a new or replaced
        database would make every folder look like one. Only counts are logged.
        """
        paths = self.settings.paths
        report = run_gc(
            self.db, self.data_dir, paths.resolve(paths.index_cache_dir), self.settings.storage
        )
        if startup:  # quick scans live in memory: none from an earlier run is valid now
            purge_quick_scans(self.data_dir / "quickscans", self.started_at, report)
        if report.count:
            self.db.log(SYSTEM_OPERATOR, "Clean-up", "—", report.summary())
        self._publish_changed_alerts(report)
        if report.orphans_kept:
            logger.warning(
                "Clean-up kept %d evidence folder(s) with no alert in the database. "
                "Run `spyderweb gc --orphans` to delete them.",
                report.orphans_kept,
            )
        if report.failed:
            logger.warning("Clean-up could not delete %d item(s)", report.failed)
        return report

    def shutdown(self) -> None:
        """Stop every camera and the warm-up, then wait for their threads, so none is still
        inside the camera or model libraries when Python exits (which crashes it). A camera
        stuck reading delays closing by SHUTDOWN_WAIT_S at most."""
        with self._threads_lock:
            self.closing.set()
            threads = list(self._threads)
        if self.cleanup:
            self.cleanup.stop()
        self.backups.stop()
        for source_id in list(self.sources):
            self.remove_source(source_id)
        deadline = time.monotonic() + SHUTDOWN_WAIT_S
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        still_running = sum(thread.is_alive() for thread in threads)
        if still_running:
            logger.warning("Closed with %d camera or start-up task(s) still running", still_running)
        release_data_folder(self._in_use)  # a restore may use the data folder now
        self._in_use = None
