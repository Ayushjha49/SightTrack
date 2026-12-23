"""The Stage A classroom tool (eval/experiments/e15_classroom.py), on made-up pictures.

A "face" is a filled square whose grey value says who it is. The stand-in detector finds
squares, and misses the ones that are too small once a picture is shrunk to 640 px, as the real
detector does. No models and no real photos are used.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

from spyderweb.config import PROJECT_ROOT
from spyderweb.perception.engine import AlignedFace, DetectedFace

TOOL = PROJECT_ROOT / "eval" / "experiments" / "e15_classroom.py"
spec = importlib.util.spec_from_file_location("e15_classroom", TOOL)
e15 = importlib.util.module_from_spec(spec)
sys.modules["e15_classroom"] = e15
spec.loader.exec_module(e15)

SMALLEST = 40  # the stand-in detector's smallest face, in pixels, after shrinking to 640
ANNA, BEN, CARA, NOBODY = 40, 80, 120, 230  # grey values: who each face is
OTHERS = list(range(150, 181))  # 31 more absent people (they never appear in the video)


def identity(grey: float) -> np.ndarray:
    """A narrow bump at the grey value: the video moves grey values a little, and a face a few
    values away still matches, while one 10 or more away doesn't."""
    bins = np.arange(256)
    vector = np.exp(-((bins - grey) ** 2) / 8.0).astype(np.float32)
    return vector / np.linalg.norm(vector)


class Squares:
    """Finds the squares; in a picture bigger than 640 px it works on it shrunk to 640. The
    eyes are 0.4 of the square apart."""

    def detect(self, image: np.ndarray) -> list[AlignedFace]:
        h, w = image.shape[:2]
        scale = min(1.0, 640 / max(h, w))
        grey = image[:, :, 0]
        n, labels, stats, _ = cv2.connectedComponentsWithStats((grey > 20).astype(np.uint8))
        faces = []
        for i in range(1, n):
            x, y, bw, bh, _ = stats[i]
            if min(bw, bh) * scale < SMALLEST:
                continue
            value = int(np.median(grey[labels == i]))
            eyes = [[x + 0.3 * bw, y + 0.4 * bh], [x + 0.7 * bw, y + 0.4 * bh]]
            mouth = [
                [x + 0.5 * bw, y + 0.6 * bh],
                [x + 0.35 * bw, y + 0.8 * bh],
                [x + 0.65 * bw, y + 0.8 * bh],
            ]
            faces.append(
                AlignedFace(
                    (int(x), int(y), int(x + bw), int(y + bh)), np.array(eyes + mouth, np.float32),
                    0.9, 0.4 * bw, 0.8, np.full((112, 112, 3), value, np.uint8),
                )
            )  # fmt: skip
        return faces


class Engine:
    model_name = "arcface_r50"

    def __init__(self):
        self.detector = Squares()

    def embed_faces(self, faces, quality_gate=None):
        return [
            DetectedFace(f.bbox, f.landmarks, f.det_score, f.interocular_px, f.quality,
                         self.embed_crop(f.crop))
            for f in faces
        ]  # fmt: skip

    def embed_crop(self, crop: np.ndarray) -> np.ndarray:
        values = crop[:, :, 0][crop[:, :, 0] > 20]
        return identity(float(np.median(values)))

    def largest_face(self, image):
        faces = self.embed_faces(self.detector.detect(image))
        return max(faces, key=lambda f: f.area, default=None)


def picture(faces: list[tuple[int, int, int, int]], w: int = 1280, h: int = 720) -> np.ndarray:
    """(x, y, size, grey) squares on black."""
    image = np.zeros((h, w, 3), np.uint8)
    for x, y, size, grey in faces:
        image[y : y + size, x : x + size] = grey
    return image


def photo(path: Path, grey: int, size: tuple[int, int] = (250, 200)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), np.full((*size, 3), grey, np.uint8))


# Anna across the edge of the first tile (it ends at x = 640), Ben inside it, and a stranger.
# All are 60 px (24 px between the eyes): 30 px once shrunk to 640, too small for today's way.
CLASS = [(600, 300, 60, ANNA), (200, 100, 60, BEN), (1000, 500, 60, NOBODY)]


def lesson_folder(
    root: Path, frames: list[np.ndarray] | None = None, absent: int = 32, seconds: int = 70
) -> Path:
    """Anna (row 1), Ben (row 2), and `absent` people not in the room in two groups."""
    folder = root / "lesson"
    folder.mkdir()
    (folder / "students.csv").write_text("name,row\nAnna Lee,1\nBen Rai,2\n")
    photo(folder / "students" / "Anna Lee.png", ANNA)
    photo(folder / "students" / "Ben Rai.png", BEN)
    for i, grey in enumerate([CARA, *OTHERS][:absent]):
        group = "friends" if i < 16 else "scface"
        photo(folder / "absent" / group / f"{'cara' if i == 0 else f'{i:03d}'}.png", grey)
    writer = cv2.VideoWriter(
        str(folder / "lesson.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 2, (1280, 720)
    )
    frames = frames or [picture(CLASS)]
    for i in range(seconds * 2):
        writer.write(frames[min(i // 60, len(frames) - 1)])  # a new picture every 30 s
    writer.release()
    return folder


def tick_all(folder: Path, summary: dict, answer: str = "right", only=None) -> None:
    """Tick the faces as the review page would save them."""
    ticks = {
        tid: {"answer": answer, "face": face}
        for tid, face in summary["to_tick"].items()
        if only is None or only(tid)
    }
    (folder / "ticks.json").write_text(json.dumps(ticks))


@pytest.fixture
def settings():
    return e15.settings_without_data(None)


# Finding faces ----------------------------------------------------------------------------


def test_tiles_overlap_and_reach_every_edge():
    boxes = e15.tile_boxes(1920, 1080)
    assert {(x, y) for x, y, _, _ in boxes} == {
        (x, y) for x in (0, 512, 1024, 1280) for y in (0, 440)
    }
    assert all((w, h) == (640, 640) for *_, w, h in boxes)
    assert e15.tile_boxes(500, 300) == [(0, 0, 500, 300)]


def test_a_face_cut_by_a_tile_edge_is_counted_once():
    image = picture([(600, 300, 60, ANNA)])
    faces = e15.faces_in_tiles(Squares(), image)
    assert [f.bbox for f in faces] == [(600, 300, 660, 360)]  # whole, from the next tile
    assert e15.faces_640(Squares(), image) == []  # today's way loses it


def test_a_face_in_two_overlapping_tiles_is_counted_once():
    # Both faces are whole in two tiles across and two tiles down: four copies each.
    faces = e15.faces_in_tiles(Squares(), picture([(560, 100, 60, ANNA), (900, 300, 100, BEN)]))
    assert sorted(f.bbox for f in faces) == [(560, 100, 620, 160), (900, 300, 1000, 400)]


def test_a_big_front_row_face_is_found_by_the_whole_picture_pass():
    image = picture([(400, 100, 400, ANNA)], 1920, 1080)  # wider than the tile overlap
    faces = e15.faces_in_tiles(Squares(), image)
    assert [f.bbox for f in faces] == [(400, 100, 800, 500)]


# Matching ---------------------------------------------------------------------------------

A, B = np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])


def unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def test_two_faces_never_become_the_same_student():
    faces = np.array([unit([0.9, 0.1, 0.4]), unit([1.0, 0.0, 0.1])])
    pairs = e15.assign(faces, np.array([A, B]), 0.36)
    assert [(f, p) for f, p, _ in pairs] == [(1, 0)]  # the closer face is Anna, once


def test_a_face_whose_closest_person_is_taken_stays_unknown():
    # The second face is closest to Anna (0.8) but would pass as Ben (0.6): it is never Ben.
    faces = np.array([A, unit([0.8, 0.6, 0.0])])
    pairs = e15.assign(faces, np.array([A, B]), 0.36)
    assert [(f, p) for f, p, _ in pairs] == [(0, 0)]


def test_one_face_is_only_ever_one_student():
    pairs = e15.assign(np.array([A]), np.array([A, unit([0.8, 0.6, 0.0])]), 0.36)
    assert [(f, p) for f, p, _ in pairs] == [(0, 0)]


def test_an_unknown_face_stays_unknown():
    gallery = np.array([identity(ANNA), identity(BEN)])
    assert e15.assign(np.array([identity(NOBODY)]), gallery, 0.36) == []
    assert e15.assign(np.zeros((0, 256)), gallery, 0.36) == []


# The folder -------------------------------------------------------------------------------


def test_a_folder_inside_the_project_is_refused(tmp_path):
    for inside in (PROJECT_ROOT, PROJECT_ROOT / "data" / "lesson", PROJECT_ROOT / "eval"):
        with pytest.raises(e15.FolderProblem, match="outside the project"):
            e15.refuse_inside(inside, [PROJECT_ROOT])
    with pytest.raises(e15.FolderProblem, match="holds"):
        e15.refuse_inside(PROJECT_ROOT.parent, [PROJECT_ROOT])
    link = tmp_path / "looks-outside"
    link.symlink_to(PROJECT_ROOT / "eval")
    with pytest.raises(e15.FolderProblem, match="outside the project"):
        e15.refuse_inside(link, [PROJECT_ROOT])
    assert e15.refuse_inside(tmp_path, [PROJECT_ROOT]) == tmp_path.resolve()


def test_the_folder_is_checked_before_anything_runs(tmp_path):
    folder = lesson_folder(tmp_path, absent=2)
    lesson = e15.read_lesson(folder)
    assert [(p.name, p.row, p.group) for p in lesson.people] == [
        ("Anna Lee", 1, "students"), ("Ben Rai", 2, "students"),
        ("001", None, "friends"), ("cara", None, "friends"),
    ]  # fmt: skip
    (folder / "students" / "Ben Rai.png").unlink()
    with pytest.raises(e15.FolderProblem, match="Ben Rai: no photo"):
        e15.read_lesson(folder)
    (folder / "students.csv").write_text("name\nAnna Lee\n")
    with pytest.raises(e15.FolderProblem, match="name and row"):
        e15.read_lesson(folder)
    (folder / "second.mov").write_bytes(b"")
    with pytest.raises(e15.FolderProblem, match="exactly one lesson video"):
        e15.read_lesson(folder)


def test_every_skipped_file_is_listed_with_its_reason(tmp_path, settings):
    folder = lesson_folder(tmp_path)
    (folder / "students" / "notes.txt").write_text("seats")
    (folder / "students" / "Old photo.heic").write_bytes(b"heic")
    (folder / "students" / "Zoe.png").write_bytes(
        (folder / "students" / "Anna Lee.png").read_bytes()
    )
    (folder / "absent" / "friends" / "dan.HEIC").write_bytes(b"heic")
    (folder / "absent" / "loose.jpg").write_bytes(b"")
    (folder / "absent" / "friends" / "more").mkdir()
    (folder / "plan.docx").write_bytes(b"")
    (folder / ".DS_Store").write_bytes(b"")
    photo(folder / "absent" / "friends" / "blank.png", 0)  # no face in it
    summary = e15.run(folder, Engine(), settings, draws=20)
    heic = "Open it in Preview, choose File, Export, and pick JPEG"
    assert summary["skipped"] == [
        "students/Old photo.heic: a HEIC photo can't be read. " + heic,
        "students/Zoe.png: nobody of this name in students.csv",
        "students/notes.txt: not a .jpg, .jpeg or .png photo",
        "absent/friends/dan.HEIC: a HEIC photo can't be read. " + heic,
        "absent/friends/more: folders in here are not read",
        "absent/loose.jpg: put it in a group folder, for example absent/friends/",
        "plan.docx: not used by the tool",
        "absent/friends/blank.png: no face found in it",
    ]
    report = (folder / "e15-report.txt").read_text()
    assert all(line in report for line in summary["skipped"])


def test_a_student_photo_that_cannot_be_used_stops_the_run(tmp_path, settings):
    folder = lesson_folder(tmp_path)
    (folder / "students" / "Ben Rai.png").unlink()
    (folder / "students" / "Ben Rai.heic").write_bytes(b"heic")
    with pytest.raises(e15.FolderProblem, match="Ben Rai.heic: a HEIC photo .* pick JPEG"):
        e15.read_lesson(folder)
    photo(folder / "students" / "Ben Rai.png", 0)  # no face in it
    with pytest.raises(e15.FolderProblem, match="Ben Rai.png: no face found"):
        e15.run(folder, Engine(), settings, draws=20)


# The whole run ----------------------------------------------------------------------------


def test_a_lesson_is_worked_out_and_written_into_its_folder(tmp_path, settings):
    folder = lesson_folder(tmp_path)
    summary = e15.run(folder, Engine(), settings, draws=50)

    assert summary["bursts"] == 3 and summary["per_lesson"] == 3
    tiles, old = summary["methods"]["tiles"], summary["methods"]["640"]
    assert [(r["row"], r["recognised_3plus"], r["found"]) for r in tiles["rows"]] == [
        (1, 1.0, 1),
        (2, 1.0, 1),
    ]
    assert [r["recognised_once"] for r in old["rows"]] == [0.0, 0.0]  # today's way finds nobody
    assert [(a["group"], a["people"], a["whole_video_once"]) for a in tiles["absent"]] == [
        ("friends", 16, 0),
        ("scface", 16, 0),
    ]
    assert tiles["faces_found"] == [3] * 9  # 3 faces in each picture, none counted twice
    assert summary["level"] == settings.matching.provisional_thresholds["arcface_r50"]

    page = (folder / "e15-review.html").read_text()
    assert page.count('type="radio"') == 2 * 6  # Anna and Ben in each of the 3 bursts
    assert "students/Anna%20Lee.png" in page and "http" not in page.split("<script>")[0]
    assert len(list((folder / "e15-faces").glob("*.jpg"))) == 6
    assert (folder / "e15-rows.csv").read_text().startswith("method,row,students,found")


def test_never_a_pass_until_every_student_face_is_ticked(tmp_path, settings):
    folder = lesson_folder(tmp_path)
    first = e15.run(folder, Engine(), settings, draws=50)
    assert first["verdict"].word == "not checked yet"
    assert first["verdict"].reasons[:2] == [
        "6 faces are still to tick on e15-review.html",
        "would be PASS if every face ticked is right:",
    ]
    assert "Result (tiles): NOT CHECKED YET" in (folder / "e15-report.txt").read_text()

    tick_all(folder, first, only=lambda tid: tid != next(iter(first["to_tick"])))
    assert (
        e15.run(folder, Engine(), settings, draws=50)["verdict"].reasons[0].startswith("1 face is")
    )

    tick_all(folder, first)
    ticked = e15.run(folder, Engine(), settings, draws=50)
    assert (ticked["verdict"].word, ticked["ticks"], ticked["still_to_tick"]) == ("pass", 6, 0)
    assert "Result (tiles): PASS" in (folder / "e15-report.txt").read_text()


def test_a_fail_is_shown_before_any_tick(tmp_path, settings):
    folder = lesson_folder(tmp_path, [picture(CLASS[:1])])  # Ben is never seen
    summary = e15.run(folder, Engine(), settings, draws=50)
    assert summary["verdict"].word == "fail" and summary["still_to_tick"] == 3


def test_faces_ticked_wrong_are_left_out(tmp_path, settings):
    folder = lesson_folder(tmp_path)
    first = e15.run(folder, Engine(), settings, draws=50)
    anna = next(p for p in e15.read_lesson(folder).people if p.name == "Anna Lee")
    tick_all(folder, first)
    ticks = json.loads((folder / "ticks.json").read_text())
    ticks[e15.tick_id(0, anna)]["answer"] = "wrong"
    (folder / "ticks.json").write_text(json.dumps(ticks))
    summary = e15.run(folder, Engine(), settings, draws=50)
    rows = summary["methods"]["tiles"]["rows"]
    assert (rows[0]["ticked_right"], rows[0]["ticked_wrong"], rows[0]["recognised_3plus"]) == (
        2,
        1,
        0.0,
    )
    assert summary["verdict"].word == "fail"  # half the class in 3+ bursts: under 75%


def test_a_tick_for_a_face_that_has_changed_is_asked_again(tmp_path, settings):
    folder = lesson_folder(tmp_path)
    first = e15.run(folder, Engine(), settings, draws=50)
    tick_all(folder, first)
    assert e15.run(folder, Engine(), settings, draws=50)["verdict"].word == "pass"

    other_level = e15.run(folder, Engine(), settings, level=0.3, draws=50)
    assert (other_level["ticks"], other_level["stale"]) == (0, 6)
    assert other_level["verdict"].word == "not checked yet"
    report = (folder / "e15-report.txt").read_text()
    assert (
        "6 ticks were for faces that have changed since (another level, video or photo)" in report
    )

    photo(folder / "students" / "Anna Lee.png", ANNA, (300, 240))  # a new photo of Anna
    new_photo = e15.run(folder, Engine(), settings, draws=50)
    assert (new_photo["ticks"], new_photo["stale"], new_photo["still_to_tick"]) == (3, 3, 3)

    old_style = {tid: "right" for tid in first["to_tick"]}  # no face named: never trusted
    (folder / "ticks.json").write_text(json.dumps(old_style))
    assert e15.run(folder, Engine(), settings, draws=50)["stale"] == 6


def test_the_review_page_drops_a_saved_tick_whose_face_changed(tmp_path, settings):
    folder = lesson_folder(tmp_path)
    e15.run(folder, Engine(), settings, draws=20)
    page = (folder / "e15-review.html").read_text()
    assert 'data-face="' in page and "faces[name] === tick.face" in page


def test_a_face_under_24_px_between_the_eyes_is_not_counted(tmp_path, settings):
    small_ben = [(600, 300, 60, ANNA), (200, 100, 50, BEN)]  # 20 px between Ben's eyes
    folder = lesson_folder(tmp_path, [picture(small_ben)])
    first = e15.run(folder, Engine(), settings, draws=50)
    tiles = first["methods"]["tiles"]
    assert [r["recognised_once"] for r in tiles["rows"]] == [1.0, 0.0]
    assert tiles["small"] == {"faces": 3, "absent": 0, "right": 0, "wrong": 0, "not_ticked": 3}
    assert first["verdict"].word == "fail"  # only Anna counts
    assert "under 24 px: not counted" in (folder / "e15-review.html").read_text()

    tick_all(folder, first, only=lambda tid: tid.endswith("-small"))
    ticks = json.loads((folder / "ticks.json").read_text())
    next(iter(ticks.values()))["answer"] = "wrong"
    (folder / "ticks.json").write_text(json.dumps(ticks))
    again = e15.run(folder, Engine(), settings, draws=50)
    assert again["methods"]["tiles"]["small"] == {
        "faces": 3, "absent": 0, "right": 2, "wrong": 1, "not_ticked": 0,
    }  # fmt: skip
    report = (folder / "e15-report.txt").read_text()
    assert "Faces under 24 px between the eyes (not counted as recognised): 3. " in report
    assert "Students: 2 ticked right, 1 ticked wrong, 0 not ticked" in report


def test_an_absent_person_recognised_once_is_reported_and_blocks_a_pass(tmp_path, settings):
    with_cara = picture([*CLASS, (900, 100, 60, CARA)])
    folder = lesson_folder(tmp_path, [picture(CLASS), with_cara, picture(CLASS)], absent=16)
    tick_all(folder, e15.run(folder, Engine(), settings, draws=50))
    summary = e15.run(folder, Engine(), settings, draws=50)
    friends = summary["methods"]["tiles"]["absent"][0]
    assert (friends["group"], friends["whole_video_once"], friends["whole_video_3plus"]) == (
        "friends",
        1,
        0,
    )
    assert summary["verdict"].word == "in between"  # 1 of 16 is over 5%
    assert any("raise the attendance match level" in r for r in summary["verdict"].reasons)


def test_too_few_absent_people_is_never_a_pass(tmp_path, settings):
    folder = lesson_folder(tmp_path, absent=27)
    tick_all(folder, e15.run(folder, Engine(), settings, draws=50))
    summary = e15.run(folder, Engine(), settings, draws=50)
    assert summary["verdict"].word == "in between"
    assert summary["verdict"].reasons[0] == (
        "only 27 people not in the room have a usable photo: 3 more needed (at least 30)"
    )


# The verdict ------------------------------------------------------------------------------


def people(absent: int = 30) -> list:
    return [
        e15.Person("S1", "a", Path("a"), 1, "students"),
        e15.Person("S2", "b", Path("b"), 2, "students"),
        *[e15.Person(f"A{i}", str(i), Path(str(i)), None, "friends") for i in range(absent)],
    ]


def counts(students: list[int], absent: list[int] | None = None, draws: int = 100) -> np.ndarray:
    row = students + (absent if absent is not None else [0] * 30)
    return np.tile(np.array(row), (draws, 1))


def test_the_verdict_lines():
    everyone = people()
    assert e15.verdict(counts([3, 4]), everyone, [20.0], 0.36).word == "pass"
    assert e15.verdict(counts([3, 1]), everyone, [20.0], 0.36).word == "fail"  # 50% seen
    assert e15.verdict(counts([3, 3], [3] + [0] * 29), everyone, [20.0], 0.36).word == "fail"
    slow = e15.verdict(counts([3, 3]), everyone, [61.0], 0.36)
    assert slow.word == "in between" and "61 s" in slow.reasons[0]
    once = e15.verdict(counts([3, 3], [1, 2, 1] + [0] * 27), everyone, [20.0], 0.36)  # 10%
    assert once.word == "in between" and "raise the attendance match level" in once.reasons[0]
    assert e15.verdict(counts([3, 3], [1] + [0] * 29), everyone, [20.0], 0.36).word == "pass"


def test_a_pass_needs_30_absent_people():
    few = e15.verdict(counts([3, 3], [0] * 29), people(29), [20.0], 0.36)
    assert few.word == "in between"
    assert "1 more needed (at least 30)" in few.reasons[0]


def test_not_checked_yet_says_what_the_result_would_be():
    waiting = e15.verdict(counts([3, 3]), people(), [20.0], 0.36, to_tick=4)
    assert waiting.word == "not checked yet"
    assert waiting.reasons[:2] == [
        "4 faces are still to tick on e15-review.html",
        "would be PASS if every face ticked is right:",
    ]
    between = e15.verdict(counts([3, 3]), people(), [61.0], 0.36, to_tick=1)
    assert between.reasons[1] == "would be IN BETWEEN if every face ticked is right:"
    assert e15.verdict(counts([3, 1]), people(), [20.0], 0.36, to_tick=4).word == "fail"


def test_one_lucky_choice_of_bursts_cannot_decide_it():
    lucky = counts([3, 3], draws=100)
    lucky[:90, 1] = 2  # the back row reaches 3 bursts in only 10 of 100 choices
    assert e15.verdict(lucky, people(), [20.0], 0.36).word == "fail"
    mostly = counts([3, 3], draws=100)
    mostly[:10, 1] = 2  # met in 90%, short of 95%
    assert e15.verdict(mostly, people(), [20.0], 0.36).word == "in between"
