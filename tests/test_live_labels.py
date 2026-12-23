"""The live view's label under a matching face: "Anna Lee? 71%".

Only what is drawn changes. The same faces make the same sightings as before, with the same
scores, and faces below the level needed get no name and no score."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from spyderweb.api import annotate as annotate_module
from spyderweb.api.annotate import CANDIDATE, CANDIDATE_TEXT, match_label, score_text
from spyderweb.api.runtime import Runtime
from spyderweb.config import Settings
from spyderweb.perception.engine import DetectedFace
from spyderweb.storage.db import Database
from spyderweb.types import Frame, Template
from spyderweb.watch.runner import FaceDecision, LiveWatch
from spyderweb.watch.watchlist import Watchlist, WatchMatch
from test_api import settings_in

THRESHOLD = 0.36  # only for the labels made directly below; the app reads its own
NAMES = {"SUB-0001": "Anna Lee"}


def unit(v):
    return (v / np.linalg.norm(v)).astype(np.float32)


rng = np.random.default_rng(7)
SUBJECT = unit(rng.normal(size=512))
_other = rng.normal(size=512)
ORTHOGONAL = unit(_other - (_other @ SUBJECT) * SUBJECT)


def similar(score: float) -> np.ndarray:
    """A face whose similarity to SUBJECT is exactly `score`."""
    return unit(score * SUBJECT + np.sqrt(1 - score**2) * ORTHOGONAL)


def face(embedding, x: int = 40) -> DetectedFace:
    return DetectedFace(
        bbox=(x, 40, x + 60, 120),
        landmarks=np.zeros((5, 2), np.float32),
        det_score=0.9,
        interocular_px=30,
        quality=0.8,
        embedding=embedding,
    )


def decision(template_id: str, score: float, candidate: bool = True) -> FaceDecision:
    return FaceDecision(
        face(np.ones(4, np.float32) / 2), 1, WatchMatch(template_id, score), candidate
    )


# The words ---------------------------------------------------------------------------------


def test_a_match_says_the_name_with_a_question_mark_and_the_score():
    assert match_label("SUB-0001", 0.713, THRESHOLD, NAMES) == "Anna Lee? 71%"


def test_the_score_is_rounded_like_the_app_and_gets_a_decimal_only_when_needed():
    assert score_text(0.713, 0.36) == "71%"
    assert score_text(1.0, 0.36) == "100%"
    assert score_text(0.364, 0.36) == "36.4%"  # would look equal to the 36% needed
    assert score_text(0.36, 0.36) == "36%"
    assert score_text(0.3749, 0.36) == "37%"


def test_a_long_name_is_shortened():
    long = {"SUB-0001": "Alexandrina Wilhelmina Featherstonehaugh"}
    label = match_label("SUB-0001", 0.71, THRESHOLD, long)
    assert label == "Alexandrina Wilhelmin...? 71%"
    assert len(label.split("?")[0]) <= 24


def test_a_name_the_picture_cant_draw_says_possible_match_never_question_marks():
    nepali = {"SUB-0001": "राम बहादुर थापा"}
    assert match_label("SUB-0001", 0.71, THRESHOLD, nepali) == "Possible match 71%"
    accented = {"SUB-0001": "Zoë Ćirić"}
    assert match_label("SUB-0001", 0.71, THRESHOLD, accented) == "Possible match 71%"


def test_a_quick_look_photo_says_unsaved_photo():
    assert match_label("QS-ABC123", 0.71, THRESHOLD, NAMES) == "Unsaved photo? 71%"


def test_a_removed_person_has_no_label_of_their_own():
    assert match_label("SUB-0009", 0.71, THRESHOLD, NAMES) is None


# Drawing -----------------------------------------------------------------------------------


def drawn(monkeypatch, decisions, label_for):
    """The labels written on the picture, with the colours of their boxes and text."""
    texts, boxes = [], []
    real_text, real_rect = annotate_module.cv2.putText, annotate_module.cv2.rectangle

    def text(image, label, origin, font, scale, colour, *args, **kwargs):
        texts.append((label, colour))
        return real_text(image, label, origin, font, scale, colour, *args, **kwargs)

    def rect(image, a, b, colour, *args, **kwargs):
        boxes.append(colour)
        return real_rect(image, a, b, colour, *args, **kwargs)

    monkeypatch.setattr(annotate_module.cv2, "putText", text)
    monkeypatch.setattr(annotate_module.cv2, "rectangle", rect)
    annotate_module.annotate(np.zeros((240, 320, 3), np.uint8), decisions, label_for)
    monkeypatch.undo()
    return texts, boxes


def test_a_match_is_drawn_in_the_score_colour_with_dark_text(monkeypatch):
    texts, boxes = drawn(
        monkeypatch,
        [decision("SUB-0001", 0.713)],
        lambda d: match_label(d.match.template_id, d.match.score, THRESHOLD, NAMES),
    )
    assert texts == [("Anna Lee? 71%", CANDIDATE_TEXT)]
    assert boxes == [CANDIDATE, CANDIDATE]  # the face's box and the label's box
    assert CANDIDATE == (0x66, 0x94, 0xFF)  # #FF9466 in the picture's colour order


def test_below_the_level_needed_there_is_no_name_and_no_score(monkeypatch):
    texts, _ = drawn(
        monkeypatch,
        [decision("SUB-0001", 0.30, candidate=False)],
        lambda d: match_label(d.match.template_id, d.match.score, THRESHOLD, NAMES),
    )
    assert texts[0][0] == "#1"


def test_a_removed_persons_face_is_drawn_like_any_other(monkeypatch):
    texts, boxes = drawn(
        monkeypatch,
        [decision("SUB-0009", 0.71)],
        lambda d: match_label(d.match.template_id, d.match.score, THRESHOLD, NAMES),
    )
    assert texts[0][0] == "#1" and CANDIDATE not in boxes


# The names the live view uses ----------------------------------------------------------------


@pytest.fixture
def rt(tmp_path):
    runtime = Runtime(settings_in(tmp_path))
    photo = tmp_path / "anna.jpg"
    photo.write_bytes(b"not read here")
    runtime.db.add_subject("SUB-0001", "Anna Lee", "asha", 0.8, [photo], consent_by="asha")
    yield runtime
    runtime.shutdown()
    runtime.db.close()


def shown_label(rt: Runtime, monkeypatch, template_id="SUB-0001", score=0.713) -> str:
    """Draw one matching face the way a camera's live tile is drawn, and read its label."""
    texts: list[str] = []
    real = annotate_module.cv2.putText

    def remember(image, label, *args, **kwargs):
        texts.append(label)
        return real(image, label, *args, **kwargs)

    monkeypatch.setattr(annotate_module.cv2, "putText", remember)
    state = SimpleNamespace(
        watch=SimpleNamespace(threshold=0.36), latest_jpeg=b"", offline_since=None
    )
    image = np.zeros((240, 320, 3), np.uint8)
    rt._show(state, Frame("CAM-01", 0, 0.0, image), [decision(template_id, score)])
    monkeypatch.undo()
    return texts[0]


def test_a_renamed_person_is_right_in_the_label_straight_away(rt, monkeypatch):
    assert shown_label(rt, monkeypatch) == "Anna Lee? 71%"
    rt.db.update_subject("SUB-0001", name="Anna Rai")
    assert shown_label(rt, monkeypatch) == "Anna Rai? 71%"


def test_a_removed_person_is_gone_from_the_label_straight_away(rt, monkeypatch):
    assert shown_label(rt, monkeypatch) == "Anna Lee? 71%"
    rt.db.delete_subject("SUB-0001")
    assert shown_label(rt, monkeypatch) == "#1"


def test_the_label_uses_the_level_this_camera_matches_at(rt, monkeypatch):
    # 36.4% would look like the 36% needed: one decimal.
    assert shown_label(rt, monkeypatch, score=0.364) == "Anna Lee? 36.4%"


def test_a_quick_look_photo_is_labelled_unsaved_photo(rt, monkeypatch):
    assert shown_label(rt, monkeypatch, template_id="QS-0A1B2C") == "Unsaved photo? 71%"


def test_names_are_not_read_from_the_database_for_every_picture(rt, monkeypatch):
    reads = []
    real = rt.db.list_subjects
    monkeypatch.setattr(rt.db, "list_subjects", lambda: (reads.append(1), real())[1])
    for _ in range(50):
        rt._subject_names()
    assert len(reads) == 1
    rt.db.update_subject("SUB-0001", name="Anna Rai")
    for _ in range(50):
        rt._subject_names()
    assert len(reads) == 2


# The same sightings as before --------------------------------------------------------------


class ScriptedEngine:
    model_name = "arcface_r50"

    def __init__(self, script):
        self.script = script

    def analyze(self, image):
        return self.script.get(int(image[0, 0, 0]), [])


class Frames:
    source_id = "CAM-01"

    def __init__(self, n: int):
        self.n = n

    def frames(self):
        for i in range(self.n):
            yield Frame(self.source_id, i, i / 5, np.full((200, 300, 3), i, np.uint8))

    def close(self):
        pass


def sightings(tmp_path: Path, name: str, on_frame) -> list[tuple]:
    settings = Settings.model_validate(
        {"paths": {"data_dir": str(tmp_path / name), "database": str(tmp_path / name / "db")}}
    )
    db = Database(settings.paths.database)
    try:
        watchlist = Watchlist([Template("SUB-0001", "arcface_r50", 1, 1, SUBJECT)])
        # A clear match walking past, a face just above the level, one just below, a stranger.
        script = {
            i: [face(similar(0.71), 20 + i), face(similar(0.30), 200), face(similar(0.37), 120)]
            for i in range(8)
        }
        watch = LiveWatch(ScriptedEngine(script), watchlist, db, settings, on_frame=on_frame)
        watch.run(Frames(8))
        assert watch.threshold == pytest.approx(0.36)  # the provisional level, read by the app
        return [(a.subject_id, round(a.best_score, 4), a.frames_seen) for a in db.list_alerts()]
    finally:
        db.close()


def test_the_same_faces_make_the_same_sightings_as_before(tmp_path, rt):
    drawn_labels: list[bytes] = []

    def show(frame, decisions):  # each analysed picture, drawn as its live tile is
        state = SimpleNamespace(watch=None, latest_jpeg=b"", offline_since=None)
        rt._show(state, frame, decisions)
        drawn_labels.append(state.latest_jpeg)

    without = sightings(tmp_path, "without-labels", on_frame=None)
    with_labels = sightings(tmp_path, "with-labels", on_frame=show)
    assert with_labels == without
    # One sighting, as before: both faces at or above 36% count towards it (8 pictures each),
    # the one at 30% doesn't, and its best score is the clear match's.
    assert without == [("SUB-0001", 0.71, 16)]
    assert drawn_labels and all(drawn_labels)
