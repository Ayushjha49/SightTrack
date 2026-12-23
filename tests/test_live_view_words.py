"""The words drawn on the live view are plain: a face that may be someone on the list says so."""

from __future__ import annotations

import numpy as np
import pytest

from spyderweb.api import annotate as annotate_module
from spyderweb.perception.engine import DetectedFace
from spyderweb.watch.runner import FaceDecision


def _face(embedding: np.ndarray | None, bbox=(20, 20, 80, 90)) -> DetectedFace:
    return DetectedFace(
        bbox=bbox,
        landmarks=np.zeros((5, 2), np.float32),
        det_score=0.9,
        interocular_px=30.0,
        quality=0.8,
        embedding=embedding,
    )


def _labels(monkeypatch, decisions: list[FaceDecision]) -> list[str]:
    written: list[str] = []
    real = annotate_module.cv2.putText

    def remember(image, text, *args, **kwargs):
        written.append(text)
        return real(image, text, *args, **kwargs)

    monkeypatch.setattr(annotate_module.cv2, "putText", remember)
    annotate_module.annotate(np.zeros((120, 160, 3), np.uint8), decisions)
    return written


def test_a_possible_match_says_possible_match(monkeypatch):
    unit = np.ones(4, np.float32) / 2
    decision = FaceDecision(_face(unit), track_id=1, match=None, candidate=True)
    labels = _labels(monkeypatch, [decision])
    assert labels == ["Possible match"]
    assert not any("CANDIDATE" in label for label in labels)


def test_other_faces_keep_their_short_labels(monkeypatch):
    unit = np.ones(4, np.float32) / 2
    labels = _labels(
        monkeypatch,
        [
            FaceDecision(_face(unit), track_id=2, match=None, candidate=False),
            FaceDecision(_face(None), track_id=3, match=None, candidate=False),
        ],
    )
    assert labels == ["#2", "#3 LOW QUALITY"]


def _drawn(monkeypatch, width: int, bbox=(100, 60, 220, 200)):
    """Where the label of one possible match is drawn, on a picture this wide."""
    calls: list[tuple[str, tuple]] = []
    real_text, real_rect = annotate_module.cv2.putText, annotate_module.cv2.rectangle

    def text(image, label, origin, font, scale, *args, **kwargs):
        calls.append(("text", (label, origin, scale)))
        return real_text(image, label, origin, font, scale, *args, **kwargs)

    def rect(image, a, b, *args, **kwargs):
        calls.append(("rect", (a, b)))
        return real_rect(image, a, b, *args, **kwargs)

    monkeypatch.setattr(annotate_module.cv2, "putText", text)
    monkeypatch.setattr(annotate_module.cv2, "rectangle", rect)
    face = _face(np.ones(4, np.float32) / 2, bbox)
    height = width * 9 // 16
    decision = FaceDecision(face, track_id=1, match=None, candidate=True)
    annotate_module.annotate(np.zeros((height, width, 3), np.uint8), [decision])
    monkeypatch.undo()
    (label, origin, scale) = next(args for kind, args in calls if kind == "text")
    rects = [args for kind, args in calls if kind == "rect"]
    return label, origin, scale, rects[1], height  # rects[0] is the face box


def test_the_label_grows_with_the_pictures_width_and_stays_below_the_face(monkeypatch):
    small = _drawn(monkeypatch, 640)
    large = _drawn(monkeypatch, 1920, bbox=(300, 180, 660, 600))
    assert small[0] == large[0] == "Possible match"
    assert large[2] == pytest.approx(small[2] * 3)  # three times as wide, three times as tall
    for bbox_bottom, (_, _, _, ((_, top), _), _) in ((200, small), (600, large)):
        assert top > bbox_bottom  # below the face, never over it
    # The label box is as tall as the text needs, in proportion to the width.
    small_box = small[3][1][1] - small[3][0][1]
    large_box = large[3][1][1] - large[3][0][1]
    assert large_box == pytest.approx(small_box * 3, rel=0.15)
    assert small_box >= 640 * 0.022  # readable: at least 2.2% of the width


def test_a_face_at_the_bottom_keeps_its_label_inside_the_picture(monkeypatch):
    *_, box, height = _drawn(monkeypatch, 640, bbox=(100, 250, 220, 358))
    assert box[1][1] <= height
