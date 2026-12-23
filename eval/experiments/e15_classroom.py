"""E15: Stage A of the attendance plan, on one recorded lesson.

Everything stays in the lesson folder you give, which must be outside the project, so nobody's
photos can ever be committed. Nothing is uploaded, and the app's data folder is never used.

The folder holds:

    lesson.mp4                one recorded lesson (any .mp4 .mov .m4v .avi .mkv; only one)
    students.csv              columns: name,row (row 1 is the front); optional column: photo
    students/<name>.jpg       one photo per student (.jpg .jpeg or .png), or the file named in
                              the CSV's photo column
    absent/<group>/<any>.jpg  photos of people who were NOT in the room, one person a photo,
                              one subfolder per group (for example absent/friends, absent/scface)
    ticks.json                optional: saved from the review page (see below)

Any other file is skipped, and the report lists it with the reason.

What it does:

- A burst of 3 pictures, 1 s apart, every 30 s of the video, at the video's full resolution.
- Two ways to find faces in each picture:
    tiles: overlapping 640 x 640 tiles (128 px overlap) plus one pass over the whole picture,
           as in section 4 of the plan;
    640:   today's way, the whole picture shrunk so its long side is 640 px.
- Everyone (students and absent people) is in one class list. In each picture one face can only
  be one person, and two faces never become the same person: if a face's closest person is
  already taken by a closer face, it stays unknown. A face below the match level stays unknown.
- A face with under 24 px between the eyes doesn't count as recognised (section 4 of the plan).
  Those faces are reported on their own, with their ticks, to show whether 24 is the right limit.
- A real lesson has a burst only every 2 to 3 minutes, at random times. So the result is worked
  out for many random choices of bursts (the number a lesson of this length would have), and
  the range is reported, so one lucky choice can't decide it.

It writes into the lesson folder:

    e15-report.txt      results per row, the absent groups, speed, and pass, fail or in between
    e15-rows.csv        the per-row numbers, for a spreadsheet
    e15-review.html     each recognised face beside the person's photo, to tick right or wrong
    e15-faces/          the face pictures the review page shows

A score alone can't prove a match is right. Tick each face on the review page, press "Save
ticks", put the saved ticks.json in the lesson folder and run again: faces ticked wrong are then
left out and counted as wrongly recognised. The result is never PASS until every student face
found with tiles is ticked ("NOT CHECKED YET" until then), and never with fewer than 30 usable
absent people. A tick is for one face: if the level, the video or the photo changes, the face is
different, so the tick is ignored and the face is asked again.

Run from the project root:

    uv run python eval/experiments/e15_classroom.py ~/lesson-1

Keep the lesson folder in your home folder (like ~/lesson-1), not on the Desktop or in
Documents: a Mac may copy those to iCloud.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import quote

import cv2
import numpy as np

from spyderweb.config import DEFAULT_CONFIG, LOCAL_CONFIG, PROJECT_ROOT, Settings
from spyderweb.config import _deep_merge as deep_merge
from spyderweb.config import _read_yaml as read_yaml

VIDEO_TYPES = {".mp4", ".mov", ".m4v", ".avi", ".mkv"}
PHOTO_TYPES = {".jpg", ".jpeg", ".png"}
HEIC_TYPES = {".heic", ".heif"}
HEIC_HELP = "a HEIC photo can't be read. Open it in Preview, choose File, Export, and pick JPEG"
OUTPUTS = {"e15-report.txt", "e15-rows.csv", "e15-review.html", "ticks.json", "students.csv"}
TILE, OVERLAP = 640, 128
BURST_EVERY_S, PICTURES, PICTURE_GAP_S = 30.0, 3, 1.0
LESSON_BURST_EVERY_S = 160.0  # a 40-minute lesson has about 15 bursts (section 4 of the plan)
SAME_FACE = 0.5  # boxes sharing this much of the smaller one are the same face
METHODS = ("tiles", "640")

# Stage A's lines (section 9 of the plan).
PASS_SEEN, PASS_BACK_ROW, FAIL_SEEN = 0.90, 0.80, 0.75
ABSENT_ONCE_MAX = 0.05
ABSENT_NEEDED = 30
MIN_EYES_PX = 24.0  # section 4 of the plan
BURST_LIMIT_S = 60.0
SURE = 0.95  # a line counts as met only if it holds in this share of the random choices


# The folder ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    key: str  # stable across runs, used by the ticks
    name: str
    photo: Path
    row: int | None  # None for an absent person
    group: str  # "students" or the absent group's folder name

    @property
    def absent(self) -> bool:
        return self.row is None


@dataclass
class Lesson:
    folder: Path
    video: Path
    people: list[Person]
    ticks: dict = field(default_factory=dict)  # "b007-<key>" -> {"answer": ..., "face": ...}
    skipped: list[str] = field(default_factory=list)  # "<file>: <reason>"


class FolderProblem(ValueError):  # noqa: N818 (a message for the person running it)
    pass


def refuse_inside(folder: Path, places: Sequence[Path]) -> Path:
    """The folder, resolved; refused if it is inside (or holds) the project or the data folder."""
    folder = folder.expanduser().resolve()
    for place in places:
        place = place.resolve()
        if folder == place or place in folder.parents:
            raise FolderProblem(
                f"{folder} is inside {place}. Put the lesson folder outside the project, so "
                "nobody's photos can ever be committed."
            )
        if folder in place.parents:
            raise FolderProblem(f"{folder} holds {place}. Use a folder of its own for the lesson.")
    return folder


def key_for(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def read_lesson(folder: Path) -> Lesson:
    if not folder.is_dir():
        raise FolderProblem(f"No folder at {folder}")
    videos = sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_TYPES)
    if len(videos) != 1:
        found = ", ".join(p.name for p in videos) or "none"
        raise FolderProblem(f"Put exactly one lesson video in the folder (found: {found}).")
    skipped: list[str] = []
    people = read_students(folder, skipped) + read_absent(folder, skipped)
    for path in sorted(folder.iterdir()):
        if path.name.startswith(".") or path == videos[0] or path.name in OUTPUTS:
            continue
        if path.is_dir() and path.name in {"students", "absent", "e15-faces"}:
            continue
        skipped.append(f"{path.name}: not used by the tool")
    ticks_file = folder / "ticks.json"
    ticks = json.loads(ticks_file.read_text()) if ticks_file.exists() else {}
    return Lesson(folder, videos[0], people, ticks if isinstance(ticks, dict) else {}, skipped)


def skip_reason(path: Path) -> str:
    if path.is_dir():
        return "folders in here are not read"
    if path.suffix.lower() in HEIC_TYPES:
        return HEIC_HELP
    return "not a .jpg, .jpeg or .png photo"


def visible(folder: Path) -> list[Path]:
    return (
        sorted(p for p in folder.iterdir() if not p.name.startswith(".")) if folder.is_dir() else []
    )


def read_students(folder: Path, skipped: list[str]) -> list[Person]:
    sheet = folder / "students.csv"
    if not sheet.exists():
        raise FolderProblem("No students.csv in the folder (columns: name,row).")
    with sheet.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    columns = {c.strip().lower(): c for c in (rows[0].keys() if rows else [])}
    if "name" not in columns or "row" not in columns:
        raise FolderProblem("students.csv needs the columns name and row.")
    people, problems, names = [], [], set()
    for n, cells in enumerate(rows, start=2):
        name = " ".join((cells[columns["name"]] or "").split())
        row_text = (cells[columns["row"]] or "").strip()
        if not name:
            continue
        if name.casefold() in names:
            problems.append(f"line {n}: {name} is in the list twice")
        names.add(name.casefold())
        if not row_text.isdigit() or int(row_text) < 1:
            problems.append(f"line {n}: the row of {name} must be a number from 1 (the front)")
            continue
        photo = student_photo(folder, name, (cells.get(columns.get("photo", ""), "") or "").strip())
        if photo is None:
            heic = [
                p for p in visible(folder / "students")
                if p.suffix.lower() in HEIC_TYPES and p.stem.casefold() == name.casefold()
            ]  # fmt: skip
            why = f"students/{heic[0].name}: {HEIC_HELP}" if heic else "no photo in students/"
            problems.append(f"line {n}: {name}: {why}")
            continue
        people.append(Person("S" + key_for(name), name, photo, int(row_text), "students"))
    if problems:
        raise FolderProblem("students.csv:\n  " + "\n  ".join(problems))
    if not people:
        raise FolderProblem("students.csv has no students.")
    used = {p.photo for p in people}
    for path in visible(folder / "students"):
        if path in used:
            continue
        if path.is_file() and path.suffix.lower() in PHOTO_TYPES:
            skipped.append(f"students/{path.name}: nobody of this name in students.csv")
        else:
            skipped.append(f"students/{path.name}: {skip_reason(path)}")
    return people


def student_photo(folder: Path, name: str, named: str) -> Path | None:
    if named:
        path = folder / "students" / named
        return path if path.is_file() and path.suffix.lower() in PHOTO_TYPES else None
    for path in visible(folder / "students"):
        if path.suffix.lower() in PHOTO_TYPES and path.stem.casefold() == name.casefold():
            return path
    return None


def read_absent(folder: Path, skipped: list[str]) -> list[Person]:
    people = []
    for group in visible(folder / "absent"):
        if not group.is_dir():
            skipped.append(
                f"absent/{group.name}: put it in a group folder, for example absent/friends/"
            )
            continue
        for photo in visible(group):
            label = f"{group.name}/{photo.name}"
            if photo.is_file() and photo.suffix.lower() in PHOTO_TYPES:
                people.append(Person("A" + key_for(label), photo.stem, photo, None, group.name))
            else:
                skipped.append(f"absent/{label}: {skip_reason(photo)}")
    if not people:
        raise FolderProblem(
            "No photos of absent people: put them in absent/<group>/, for example absent/friends."
        )
    return people


# Finding faces ------------------------------------------------------------------------------


def tile_boxes(width: int, height: int, size: int = TILE, overlap: int = OVERLAP):
    """(x, y, w, h) of overlapping tiles covering the picture; the last ones touch the edges."""

    def starts(length: int) -> list[int]:
        if length <= size:
            return [0]
        step = size - overlap
        out = list(range(0, length - size, step))
        return [*out, length - size]

    return [
        (x, y, min(size, width), min(size, height)) for y in starts(height) for x in starts(width)
    ]


def shifted(face, dx: int, dy: int):
    x1, y1, x2, y2 = face.bbox
    return replace(
        face, bbox=(x1 + dx, y1 + dy, x2 + dx, y2 + dy), landmarks=face.landmarks + (dx, dy)
    )


def overlap_of_smaller(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    w, h = min(ax2, bx2) - max(ax1, bx1), min(ay2, by2) - max(ay1, by1)
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((ax2 - ax1) * (ay2 - ay1), (bx2 - bx1) * (by2 - by1))
    return w * h / smaller if smaller > 0 else 0.0


def one_per_face(faces: list) -> list:
    """Each face once: a face cut by a tile edge is also whole in another tile (or in the
    whole-picture pass); the bigger, surer box is kept."""
    kept: list = []
    for face in sorted(faces, key=lambda f: f.area * f.det_score, reverse=True):
        if all(overlap_of_smaller(face.bbox, k.bbox) < SAME_FACE for k in kept):
            kept.append(face)
    return kept


def faces_in_tiles(detector, image: np.ndarray) -> list:
    h, w = image.shape[:2]
    found = list(detector.detect(image))  # the whole picture: the big front-row faces
    for x, y, tw, th in tile_boxes(w, h):
        if (tw, th) == (w, h):
            continue  # a picture no bigger than one tile was searched whole already
        tile = np.ascontiguousarray(image[y : y + th, x : x + tw])
        found += [shifted(f, x, y) for f in detector.detect(tile)]
    return one_per_face(found)


def faces_640(detector, image: np.ndarray) -> list:
    """Today's way: the detector shrinks the whole picture to 640 px on its long side."""
    return list(detector.detect(image))


FINDERS: dict[str, Callable] = {"tiles": faces_in_tiles, "640": faces_640}


# Matching -----------------------------------------------------------------------------------


def assign(vectors: np.ndarray, gallery: np.ndarray, level: float) -> list[tuple[int, int, float]]:
    """(face, person, score): each face gets only its closest person, and only if that person
    isn't already taken by a closer face in the picture. Otherwise, or below the level, the face
    stays unknown: it is never given to the next-closest person."""
    if len(vectors) == 0 or len(gallery) == 0:
        return []
    scores = vectors @ gallery.T
    closest = scores.argmax(axis=1)
    best = scores[np.arange(len(vectors)), closest]
    taken, out = set(), []
    for f in sorted(range(len(vectors)), key=lambda f: -best[f]):
        p = int(closest[f])
        if p in taken:
            continue  # a closer face is this person: this one stays unknown
        taken.add(p)
        if best[f] >= level:
            out.append((f, p, float(best[f])))
    return out


@dataclass
class Recognition:
    burst: int
    picture: int
    person: int
    score: float
    eyes_px: float
    bbox: tuple[int, int, int, int]

    @property
    def small(self) -> bool:
        return self.eyes_px < MIN_EYES_PX


@dataclass
class MethodResult:
    best: dict[tuple[int, int], Recognition] = field(default_factory=dict)  # (burst, person)
    small: dict[tuple[int, int], Recognition] = field(default_factory=dict)  # under 24 px
    closest: set[int] = field(default_factory=set)  # people some face was closest to
    burst_seconds: list[float] = field(default_factory=list)
    faces_found: list[int] = field(default_factory=list)  # per picture


def burst_times(duration_s: float) -> list[float]:
    last_start = duration_s - (PICTURES - 1) * PICTURE_GAP_S
    out, t = [], 0.0
    while t < last_start:
        out.append(t)
        t += BURST_EVERY_S
    return out


def read_picture(capture, at_s: float) -> np.ndarray | None:
    capture.set(cv2.CAP_PROP_POS_MSEC, at_s * 1000)
    ok, image = capture.read()
    return image if ok else None


def video_length(path: Path) -> float:
    capture = cv2.VideoCapture(str(path))
    fps = capture.get(cv2.CAP_PROP_FPS) or 0
    frames = capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    capture.release()
    if fps <= 0 or frames <= 0:
        raise FolderProblem(f"Can't read the video {path.name}.")
    return frames / fps


def watch(
    lesson: Lesson, engine, gallery: np.ndarray, level: float, gate: float, crops: Path | None
) -> tuple[list[float], dict[str, MethodResult]]:
    times = burst_times(video_length(lesson.video))
    results = {m: MethodResult() for m in METHODS}
    capture = cv2.VideoCapture(str(lesson.video))
    try:
        for b, start in enumerate(times):
            pictures = [read_picture(capture, start + i * PICTURE_GAP_S) for i in range(PICTURES)]
            for method in METHODS:
                result = results[method]
                to_save: list[tuple[Recognition, np.ndarray]] = []
                began = time.perf_counter()
                for i, image in enumerate(pictures):
                    if image is None:
                        continue
                    faces = engine.embed_faces(FINDERS[method](engine.detector, image), gate)
                    faces = [f for f in faces if f.embedding is not None]
                    result.faces_found.append(len(faces))
                    vectors = (
                        np.array([f.embedding for f in faces])
                        if faces
                        else np.zeros((0, gallery.shape[1]), np.float32)
                    )
                    for _f, p, _ in assign(vectors, gallery, -2.0):  # closest, at any score
                        result.closest.add(p)
                    for f, p, score in assign(vectors, gallery, level):
                        seen = Recognition(b, i, p, score, faces[f].interocular_px, faces[f].bbox)
                        kept = result.small if seen.small else result.best
                        old = kept.get((b, p))
                        if old is None or score > old.score:
                            kept[(b, p)] = seen
                            to_save.append((seen, image))
                result.burst_seconds.append(time.perf_counter() - began)  # finding and matching
                for seen, image in to_save:
                    kept = result.small if seen.small else result.best
                    if crops is not None and kept[(seen.burst, seen.person)] is seen:
                        save_crop(crops, method, seen, image)
            print(f"burst {b + 1} of {len(times)} at {clock(start)}", file=sys.stderr)
    finally:
        capture.release()
    return times, results


def crop_name(method: str, seen: Recognition) -> str:
    small = "-small" if seen.small else ""
    return f"{method}-b{seen.burst:03d}-p{seen.person:04d}{small}.jpg"


def save_crop(folder: Path, method: str, seen: Recognition, image: np.ndarray) -> None:
    x1, y1, x2, y2 = seen.bbox
    pad = int(0.25 * max(x2 - x1, y2 - y1))
    h, w = image.shape[:2]
    face = image[max(0, y1 - pad) : min(h, y2 + pad), max(0, x1 - pad) : min(w, x2 + pad)]
    if face.size:
        scale = 200 / max(face.shape[:2])
        face = cv2.resize(face, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        cv2.imwrite(str(folder / crop_name(method, seen)), face)


# Working out the result ---------------------------------------------------------------------


def tick_id(burst: int, person: Person, small: bool = False) -> str:
    return f"b{burst:03d}-{person.key}" + ("-small" if small else "")


def file_print(path: Path, whole: bool = True) -> str:
    """A short fingerprint of a file (a video: its size, start and end)."""
    digest = hashlib.sha1()
    with path.open("rb") as f:
        if whole:
            digest.update(f.read())
        else:
            size = path.stat().st_size
            digest.update(str(size).encode() + f.read(1 << 20))
            f.seek(max(0, size - (1 << 20)))
            digest.update(f.read())
    return digest.hexdigest()[:16]


def face_print(video: str, photo: str, level: float, method: str, seen: Recognition) -> str:
    """What a tick was given for: this face, matched to this photo, in this video, at this level.
    If any of them changes, the face is a different one and its tick no longer holds."""
    text = f"{video}|{photo}|{level:.4f}|{method}|{seen.burst}|{seen.picture}|{seen.bbox}"
    return key_for(text)


@dataclass
class Shown:
    """A face on the review page: the tiles one if tiles found it, else the 640 one."""

    tid: str
    method: str
    seen: Recognition
    face: str  # face_print


def faces_to_show(results: dict[str, MethodResult], people, prints) -> dict[str, Shown]:
    shown: dict[str, Shown] = {}
    for method in METHODS:
        for kept in (results[method].best, results[method].small):
            for (b, p), seen in kept.items():
                tid = tick_id(b, people[p], seen.small)
                if tid not in shown:
                    shown[tid] = Shown(tid, method, seen, prints(method, seen))
    return shown


def valid_ticks(ticks: dict, shown: dict[str, Shown]) -> tuple[dict[str, str], int]:
    """The answers that still belong to the face on the page, and how many no longer do."""
    answers, stale = {}, 0
    for tid, tick in ticks.items():
        face = shown.get(tid)
        ok = (
            isinstance(tick, dict)
            and tick.get("answer") in ("right", "wrong")
            and face is not None
            and tick.get("face") == face.face
        )
        if ok:
            answers[tid] = tick["answer"]
        else:
            stale += 1
    return answers, stale


def seen_matrix(
    result: MethodResult, people: list[Person], bursts: int, answers: dict[str, str]
) -> np.ndarray:
    """seen[person, burst]: recognised in that burst (24 px or more between the eyes), leaving
    out faces ticked wrong."""
    seen = np.zeros((len(people), bursts), bool)
    for (b, p), _ in result.best.items():
        if answers.get(tick_id(b, people[p])) != "wrong":
            seen[p, b] = True
    return seen


def still_to_tick(result: MethodResult, people: list[Person], answers: dict[str, str]) -> int:
    """Student faces counted as recognised that have no tick yet (an absent person's face is
    wrong whatever it shows, so it needs none)."""
    return sum(
        1 for (b, p) in result.best if not people[p].absent and tick_id(b, people[p]) not in answers
    )


def lesson_bursts(bursts: int, duration_s: float, wanted: int | None) -> int:
    n = wanted or max(3, round(duration_s / LESSON_BURST_EVERY_S))
    return min(n, bursts)


def random_choices(seen: np.ndarray, per_lesson: int, draws: int, seed: int) -> np.ndarray:
    """counts[draw, person]: in how many of that draw's chosen bursts the person was seen."""
    rng = np.random.default_rng(seed)
    bursts = seen.shape[1]
    counts = np.zeros((draws, seen.shape[0]), int)
    for d in range(draws):
        chosen = rng.choice(bursts, size=per_lesson, replace=False)
        counts[d] = seen[:, chosen].sum(axis=1)
    return counts


def share(values: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Per draw, the share of the masked people for whom `values` is true."""
    return values[:, mask].mean(axis=1) if mask.any() else np.zeros(values.shape[0])


def spread(values: np.ndarray) -> tuple[float, float, float]:
    return (
        float(np.median(values)),
        float(np.percentile(values, 5)),
        float(np.percentile(values, 95)),
    )


@dataclass
class Verdict:
    word: str  # "pass" | "fail" | "in between"
    reasons: list[str]


def verdict(
    counts: np.ndarray,
    people: list[Person],
    burst_seconds: Sequence[float],
    level: float,
    to_tick: int = 0,
) -> Verdict:
    """Stage A's result. A fail is shown at once; anything else is NOT CHECKED YET until every
    student face found with tiles is ticked, with the result it would be."""
    found = stage_a(counts, people, burst_seconds, level)
    if found.word == "fail" or to_tick == 0:
        return found
    return Verdict(
        "not checked yet",
        [
            f"{to_tick} {'face is' if to_tick == 1 else 'faces are'} still to tick on "
            "e15-review.html",
            f"would be {found.word.upper()} if every face ticked is right:",
            *found.reasons,
        ],
    )


def stage_a(
    counts: np.ndarray, people: list[Person], burst_seconds: Sequence[float], level: float
) -> Verdict:
    students = np.array([not p.absent for p in people])
    back = max(p.row for p in people if not p.absent)
    back_row = np.array([p.row == back for p in people])
    absent = ~students
    seen3 = share(counts >= 3, students)
    back3 = share(counts >= 3, back_row)
    absent3_any = (counts[:, absent] >= 3).any(axis=1)  # per draw
    absent_once = share(counts >= 1, absent)
    slowest = max(burst_seconds, default=0.0)

    fails, misses = [], []
    if np.median(seen3) < FAIL_SEEN:
        fails.append(
            f"only {pct(np.median(seen3))} of students recognised in 3+ bursts (fail: under 75%)"
        )
    if absent3_any.mean() >= 0.5:
        fails.append(
            f"an absent person was recognised in 3+ bursts in {pct(absent3_any.mean())} of the "
            "random choices"
        )
    if fails:
        return Verdict("fail", [*fails, "Change the camera before building more."])

    if np.mean(seen3 >= PASS_SEEN) < SURE:
        misses.append(
            f"students recognised in 3+ bursts: {pct(np.median(seen3))}, but 90% is met in only "
            f"{pct(np.mean(seen3 >= PASS_SEEN))} of the random choices (needed: 95%)"
        )
    if np.mean(back3 >= PASS_BACK_ROW) < SURE:
        misses.append(
            f"back row (row {back}) recognised in 3+ bursts: {pct(np.median(back3))}, but 80% is "
            f"met in only {pct(np.mean(back3 >= PASS_BACK_ROW))} of the random choices"
        )
    if absent3_any.mean() > 1 - SURE:
        misses.append(
            f"an absent person was recognised in 3+ bursts in {pct(absent3_any.mean())} of the "
            "random choices"
        )
    if slowest > BURST_LIMIT_S:
        misses.append(f"the slowest burst took {slowest:.0f} s (the limit is 60 s)")
    usable = int(absent.sum())
    if usable < ABSENT_NEEDED:
        misses.append(
            f"only {people_words(usable)} not in the room have a usable photo: "
            f"{ABSENT_NEEDED - usable} more needed (at least {ABSENT_NEEDED})"
        )
    raise_level = float(np.median(absent_once)) > ABSENT_ONCE_MAX
    if raise_level:
        misses.append(
            f"{pct(np.median(absent_once))} of the absent people were recognised at least once "
            f"(more than 5%): raise the attendance match level (now {level:.3f}) and test again"
        )
    if misses:
        if not raise_level:
            misses.append(
                "Change one thing (camera place, lens, light or a setting) and test again."
            )
        return Verdict("in between", misses)
    return Verdict("pass", ["every Stage A line is met in at least 95% of the random choices"])


# Writing it down ----------------------------------------------------------------------------


def people_words(n: int) -> str:
    return "1 person" if n == 1 else f"{n} people"


def pct(x: float) -> str:
    return f"{100 * x:.0f}%"


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def row_table(
    method: str, result: MethodResult, counts: np.ndarray, people: list[Person], answers: dict
) -> list[dict]:
    rows = sorted({p.row for p in people if not p.absent})
    out = []
    for row in rows:
        members = np.array([p.row == row for p in people])
        idx = set(np.flatnonzero(members))
        once, three = spread(share(counts >= 1, members)), spread(share(counts >= 3, members))
        eyes = [r.eyes_px for (_, p), r in result.best.items() if p in idx]
        checked = [answers.get(tick_id(b, people[p])) for (b, p) in result.best if p in idx]
        right, wrong = checked.count("right"), checked.count("wrong")
        out.append({
            "method": method,
            "row": row,
            "students": len(idx),
            "found": len(idx & result.closest),
            "recognised_once": once[0],
            "recognised_3plus": three[0],
            "recognised_3plus_low": three[1],
            "recognised_3plus_high": three[2],
            "ticked_right": right,
            "ticked_wrong": wrong,
            "not_ticked": len(checked) - right - wrong,
            "eyes_px_median": round(statistics.median(eyes), 1) if eyes else None,
            "eyes_px_min": round(min(eyes), 1) if eyes else None,
        })  # fmt: skip
    return out


def small_table(result: MethodResult, people: list[Person], answers: dict) -> dict:
    """The faces under 24 px between the eyes: not counted, but ticked, to test the limit."""
    out = {"faces": 0, "absent": 0, "right": 0, "wrong": 0, "not_ticked": 0}
    for (b, p), _ in result.small.items():
        out["faces"] += 1
        if people[p].absent:
            out["absent"] += 1  # wrong whatever it shows
            continue
        answer = answers.get(tick_id(b, people[p], small=True))
        out[{"right": "right", "wrong": "wrong"}.get(answer, "not_ticked")] += 1
    return out


def absent_table(counts: np.ndarray, seen: np.ndarray, people: list[Person]) -> list[dict]:
    out = []
    for group in sorted({p.group for p in people if p.absent}):
        members = np.array([p.absent and p.group == group for p in people])
        n = int(members.sum())
        once = counts[:, members] >= 1
        out.append({
            "group": group,
            "people": n,
            "once_median": float(np.median(once.sum(axis=1))),
            "once_or_twice_median": float(
                np.median(((counts[:, members] >= 1) & (counts[:, members] <= 2)).sum(axis=1))
            ),
            "three_plus_draws": float((counts[:, members] >= 3).any(axis=1).mean()),
            "once_share_median": float(np.median(once.mean(axis=1))),
            "whole_video_once": int(seen[members].any(axis=1).sum()),
            "whole_video_3plus": int((seen[members].sum(axis=1) >= 3).sum()),
        })  # fmt: skip
    return out


def report_text(run: dict) -> str:
    lines = [
        "E15: Stage A, one recorded lesson",
        "",
        f"Video: {run['video']}, {clock(run['duration'])} long, {run['bursts']} bursts "
        f"(one every {BURST_EVERY_S:.0f} s, {PICTURES} pictures {PICTURE_GAP_S:.0f} s apart).",
        f"Each random choice takes {run['per_lesson']} bursts, as a lesson this long would have; "
        f"{run['draws']} random choices.",
        f"Class list: {run['students']} students and {people_words(run['absent'])} not in the "
        "room. "
        f"Match level: {run['level']:.3f} ({run['level_from']}). Model: {run['model']}.",
        f"Ticks: {run['ticks']} faces ticked on the review page"
        + (" (faces ticked wrong are left out)." if run["ticks"] else "."),
        *(
            [
                f"{run['stale']} {'tick was' if run['stale'] == 1 else 'ticks were'} for faces "
                "that have changed since (another level, video or photo), so "
                f"{'it is' if run['stale'] == 1 else 'they are'} ignored: tick "
                f"{'that face' if run['stale'] == 1 else 'those faces'} again."
            ]
            if run["stale"]
            else []
        ),
        "",
        "Skipped files:",
        *([f"  {line}" for line in run["skipped"]] or ["  none"]),
        "",
        "Numbers in 3+ bursts are the median of the random choices, with the 5% to 95% range.",
        "'Found' means some face's closest match was this student, at any score.",
    ]
    for method in METHODS:
        m = run["methods"][method]
        lines += ["", f"== {method}: " + (
            "640 x 640 tiles at full resolution, plus the whole picture"
            if method == "tiles" else "today's way, the whole picture shrunk to 640 px"
        )]  # fmt: skip
        lines.append(
            f"{'Row':>4} {'Students':>8} {'Found':>6} {'Once':>6} {'3+ bursts':>17} "
            f"{'Ticked right/wrong/not':>23} {'Eyes px median (min)':>21}"
        )
        for r in m["rows"]:
            three = (
                f"{pct(r['recognised_3plus'])} ({pct(r['recognised_3plus_low'])}-"
                f"{pct(r['recognised_3plus_high'])})"
            )
            ticks = f"{r['ticked_right']}/{r['ticked_wrong']}/{r['not_ticked']}"
            eyes = f"{r['eyes_px_median']} ({r['eyes_px_min']})" if r["eyes_px_median"] else "none"
            lines.append(
                f"{r['row']:>4} {r['students']:>8} {r['found']:>6} {pct(r['recognised_once']):>6} "
                f"{three:>17} {ticks:>23} {eyes:>21}"
            )
        sec = m["burst_seconds"]
        lines.append(
            f"Seconds per burst: {statistics.mean(sec):.1f} on average, {max(sec):.1f} at most. "
            f"Faces found per picture: {statistics.mean(m['faces_found']):.1f} on average."
            if sec
            else "No bursts."
        )
        sm = m["small"]
        lines.append(
            f"Faces under 24 px between the eyes (not counted as recognised): {sm['faces']}. "
            f"Students: {sm['right']} ticked right, {sm['wrong']} ticked wrong, "
            f"{sm['not_ticked']} not ticked; {sm['absent']} matched an absent person (wrong)."
        )
        lines.append("Absent people (every recognition of one of them is wrong):")
        for group in run["absent_groups"]:
            if group not in {a["group"] for a in m["absent"]}:
                lines.append(f"  {group}: no usable photos (see the skipped files).")
        for a in m["absent"]:
            lines.append(
                f"  {a['group']}: {people_words(a['people'])}. Recognised at least once: "
                f"{a['once_median']:.0f} ({pct(a['once_share_median'])}), once or twice: "
                f"{a['once_or_twice_median']:.0f}; 3+ bursts in {pct(a['three_plus_draws'])} of "
                f"the random choices. In the whole video: {a['whole_video_once']} at least once, "
                f"{a['whole_video_3plus']} in 3+ bursts."
            )
    v = run["verdict"]
    lines += ["", f"Result (tiles): {v.word.upper()}"] + [f"- {r}" for r in v.reasons]
    lines += [
        "",
        "Strangers who look very different from the class are easier to tell apart, so the two",
        "absent groups are reported separately. Check the faces on e15-review.html: a score alone",
        "can't prove a match is right.",
    ]
    return "\n".join(lines) + "\n"


def review_page(
    lesson: Lesson, people: list[Person], times: list[float], run: dict, shown: dict[str, Shown]
) -> str:
    """Each recognised face beside the person's photo, with right / wrong to tick."""
    answers = run["answers"]
    by_person: dict[int, list[Shown]] = defaultdict(list)
    for face in shown.values():
        by_person[face.seen.person].append(face)
    order = sorted(by_person, key=lambda p: (people[p].absent, people[p].row or 0, people[p].name))

    def src(path: Path) -> str:
        return quote(path.relative_to(lesson.folder).as_posix())

    blocks = []
    for p in order:
        person = people[p]
        where = f"Row {person.row}" if not person.absent else f"Not in the room ({person.group})"
        faces = []
        for face in sorted(by_person[p], key=lambda x: (x.seen.small, x.seen.burst)):
            seen, choice = face.seen, answers.get(face.tid, "")
            radios = "".join(
                f'<label><input type="radio" name="{face.tid}" value="{v}" '
                f'data-face="{face.face}"{" checked" if choice == v else ""}> {word}</label>'
                for v, word in (("right", "Right"), ("wrong", "Wrong"))
            )
            small = " · <b>under 24 px: not counted</b>" if seen.small else ""
            faces.append(
                f'<figure><img src="e15-faces/{crop_name(face.method, seen)}" alt="Face at '
                f'{clock(times[seen.burst])}"><figcaption>{clock(times[seen.burst])} · '
                f"{100 * seen.score:.0f}% · {seen.eyes_px:.0f} px · {face.method}{small}"
                f'</figcaption><div class="tick">{radios}</div></figure>'
            )
        blocks.append(
            f'<section><div class="who"><img src="{src(person.photo)}" alt="Photo of '
            f'{html.escape(person.name)}"><h2>{html.escape(person.name)}</h2><p>{where}</p>'
            + ("<p><b>Every face here is wrong.</b></p>" if person.absent else "")
            + f'</div><div class="faces">{"".join(faces)}</div></section>'
        )
    return REVIEW.format(
        summary=html.escape(f"{run['verdict'].word.upper()}: " + "; ".join(run["verdict"].reasons)),
        level=f"{100 * run['level']:.0f}%",
        blocks="\n".join(blocks) or "<p>No face was recognised.</p>",
        store=json.dumps("e15-ticks-" + key_for(str(lesson.folder))),
    )


REVIEW = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>E15 review</title>
<style>
body {{ font: 16px/1.45 system-ui, sans-serif; margin: 0 auto; max-width: 1100px; padding: 24px;
  color: #16191d; background: #f4f1ec; }}
section {{ display: flex; gap: 20px; background: #fff; border-radius: 16px; padding: 16px;
  margin: 12px 0; flex-wrap: wrap; }}
.who {{ width: 180px; }} .who img {{ width: 160px; border-radius: 10px; }}
.who h2 {{ font-size: 18px; margin: 8px 0 0; overflow-wrap: anywhere; }} .who p {{ margin: 0; }}
.faces {{ display: flex; flex-wrap: wrap; gap: 12px; flex: 1; min-width: 0; }}
figure {{ margin: 0; width: 150px; }} figure img {{ width: 150px; border-radius: 10px; }}
figcaption {{ font-size: 13px; color: #555; }}
.tick label {{ margin-right: 10px; white-space: nowrap; }}
.bar {{ position: sticky; top: 0; background: #f4f1ec; padding: 8px 0; }}
button {{ font: inherit; padding: 10px 18px; border-radius: 10px; border: 0; background: #16191d;
  color: #fff; cursor: pointer; }}
</style></head><body>
<h1>Check each recognised face</h1>
<p>Each face is shown beside the photo it matched, with its score (match level {level}), the
pixels between the eyes, and the way it was found. A score alone can't prove a match is right:
tick Right or Wrong. Press "Save ticks", put the saved <b>ticks.json</b> in the lesson folder and
run the tool again. Nothing on this page is sent anywhere.</p>
<p>Result now: {summary}</p>
<p>A face whose level, video or photo has changed since it was ticked is asked again.</p>
<div class="bar"><button type="button" id="save">Save ticks</button> <span id="count"></span></div>
{blocks}
<script>
const store = {store}
const radios = [...document.querySelectorAll('input[type=radio]')]
const faces = Object.fromEntries(radios.map(r => [r.name, r.dataset.face]))
const ticks = {{}}
// Keep only ticks given to the face shown now: a changed face is asked again.
for (const [name, tick] of Object.entries(JSON.parse(localStorage.getItem(store) || '{{}}'))) {{
  if (tick && faces[name] === tick.face) ticks[name] = tick
}}
for (const r of radios) {{
  if (ticks[r.name]) r.checked = ticks[r.name].answer === r.value
  else if (r.checked) ticks[r.name] = {{answer: r.value, face: r.dataset.face}}
  r.addEventListener('change', () => {{
    ticks[r.name] = {{answer: r.value, face: r.dataset.face}}
    localStorage.setItem(store, JSON.stringify(ticks))
    count()
  }})
}}
function count() {{
  const all = new Set(radios.map(r => r.name)).size
  const done = Object.keys(ticks).length
  document.getElementById('count').textContent = done + ' of ' + all + ' ticked'
}}
count()
document.getElementById('save').addEventListener('click', () => {{
  const a = document.createElement('a')
  const file = new Blob([JSON.stringify(ticks, null, 1)], {{type: 'application/json'}})
  a.href = URL.createObjectURL(file)
  a.download = 'ticks.json'; a.click()
}})
</script></body></html>
"""


# Running it ---------------------------------------------------------------------------------


def settings_without_data(config: Path | None) -> Settings:
    """The config files only: never the choices saved in the app's data folder."""
    data = read_yaml(DEFAULT_CONFIG)
    for extra in (LOCAL_CONFIG, config):
        if extra is not None and extra.exists():
            data = deep_merge(data, read_yaml(extra))
    return Settings.model_validate(data)


def enrol(engine, lesson: Lesson, k_views: int, model: str) -> tuple[list, np.ndarray, list]:
    """Everyone with a usable photo. A student without one stops the run (the result would
    leave them out); an absent person without one is skipped and listed."""
    from spyderweb.enrolment.template import NoFaceError, build_template

    kept, vectors, students_missing = [], [], []
    for person in lesson.people:
        name = person.photo.relative_to(lesson.folder).as_posix()
        image = cv2.imread(str(person.photo))
        why = "can't be read" if image is None else ""
        if not why:
            try:
                template, _ = build_template(engine, [image], k_views, person.key, model)
            except NoFaceError:
                why = "no face found in it"
        if why and not person.absent:
            students_missing.append(f"{name}: {why}. Use another photo of {person.name}.")
        elif why:
            lesson.skipped.append(f"{name}: {why}")
        else:
            kept.append(person)
            vectors.append(template.vector)
    if students_missing:
        raise FolderProblem("Student photos:\n  " + "\n  ".join(students_missing))
    return kept, np.array(vectors), []


def run(
    folder: Path,
    engine,
    settings: Settings,
    level: float | None = None,
    per_lesson: int | None = None,
    draws: int = 1000,
    seed: int = 0,
) -> dict:
    data_dir = settings.paths.resolve(settings.paths.data_dir)
    folder = refuse_inside(folder, [PROJECT_ROOT, data_dir])
    lesson = read_lesson(folder)
    model = engine.model_name
    level_from = "given" if level is not None else "the app's provisional level, from the config"
    if level is None:
        level = settings.matching.provisional_thresholds.get(model)
        if level is None:
            raise FolderProblem(f"No match level for {model} in the config: pass --level.")
    people, gallery, _ = enrol(engine, lesson, settings.recognition.enrolment_views, model)
    if not any(p.absent for p in people):
        raise FolderProblem("No absent person has a usable photo (see the skipped files).")

    crops = folder / "e15-faces"
    crops.mkdir(exist_ok=True)
    for old in crops.glob("*.jpg"):
        old.unlink()
    times, results = watch(lesson, engine, gallery, level, settings.recognition.quality_gate, crops)
    if not times:
        raise FolderProblem("The video is too short for one burst.")
    duration = video_length(lesson.video)
    n = lesson_bursts(len(times), duration, per_lesson)
    video_id = file_print(lesson.video, whole=False)
    photo_ids = {i: file_print(p.photo) for i, p in enumerate(people)}

    def prints(method: str, seen: Recognition) -> str:
        return face_print(video_id, photo_ids[seen.person], level, method, seen)

    shown = faces_to_show(results, people, prints)
    answers, stale = valid_ticks(lesson.ticks, shown)
    summary = {
        "video": lesson.video.name, "duration": duration, "bursts": len(times),
        "per_lesson": n, "draws": draws, "level": level, "level_from": level_from,
        "model": model, "students": sum(not p.absent for p in people),
        "absent": sum(p.absent for p in people), "ticks": len(answers), "stale": stale,
        "answers": answers, "skipped": lesson.skipped, "methods": {},
        "to_tick": {tid: face.face for tid, face in shown.items()},
        "absent_groups": sorted({p.group for p in lesson.people if p.absent}),  # all, even empty
    }  # fmt: skip
    for method in METHODS:
        seen = seen_matrix(results[method], people, len(times), answers)
        counts = random_choices(seen, n, draws, seed)
        summary["methods"][method] = {
            "rows": row_table(method, results[method], counts, people, answers),
            "absent": absent_table(counts, seen, people),
            "burst_seconds": results[method].burst_seconds,
            "faces_found": results[method].faces_found or [0],
            "small": small_table(results[method], people, answers),
            "counts": counts,
        }
        if method == "tiles":
            left = still_to_tick(results[method], people, answers)
            summary["still_to_tick"] = left
            summary["verdict"] = verdict(counts, people, results[method].burst_seconds, level, left)

    (folder / "e15-report.txt").write_text(report_text(summary))
    with (folder / "e15-rows.csv").open("w", newline="") as f:
        rows = [r for m in METHODS for r in summary["methods"][m]["rows"]]
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (folder / "e15-review.html").write_text(review_page(lesson, people, times, summary, shown))
    return summary


def main(argv: Sequence[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Stage A of the attendance plan on one lesson.")
    p.add_argument("folder", type=Path, help="the lesson folder, outside the project")
    p.add_argument(
        "--level", type=float, default=None, help="match level, 0-1 (default: the app's)"
    )
    p.add_argument("--bursts", type=int, default=None, help="bursts in one random choice")
    p.add_argument("--draws", type=int, default=1000, help="how many random choices")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--config", type=Path, default=None, help="extra YAML config to merge")
    args = p.parse_args(argv)
    settings = settings_without_data(args.config)
    try:
        folder = refuse_inside(
            args.folder, [PROJECT_ROOT, settings.paths.resolve(settings.paths.data_dir)]
        )
        read_lesson(folder)  # check the folder before loading the models
        from spyderweb.perception.engine import FaceEngine

        engine = FaceEngine(settings)
        summary = run(folder, engine, settings, args.level, args.bursts, args.draws, args.seed)
    except FolderProblem as problem:
        sys.exit(str(problem))
    print(report_text(summary))
    print(f"Saved in {folder}: e15-report.txt, e15-rows.csv, e15-review.html, e15-faces/")


if __name__ == "__main__":
    main()
