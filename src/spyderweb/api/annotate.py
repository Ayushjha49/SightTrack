"""Draw the live view: tracked faces with boxes, matching the UI's colour language.

A face that matches someone gets a label under it, "Anna Lee? 71%": the name with a question
mark, because a person still decides, and the score as the app shows it everywhere else.
Only what is drawn is decided here; which faces match is decided by the watch, unchanged.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping

import cv2
import numpy as np

from spyderweb.watch.runner import FaceDecision

# BGR versions of the UI tokens.
CANDIDATE = (102, 148, 255)  # #FF9466, the score bar's colour
CANDIDATE_TEXT = (22, 25, 29)  # ink, #1D1916: dark text on the orange
TRACKED = (224, 208, 208)  # silver
LOW_QUALITY = (152, 138, 138)  # muted
VOID = (7, 3, 2)
JPEG_QUALITY = 70
MAX_WIDTH = 960


# The label's text is this share of the picture's width tall, so it reads the same on screen
# whatever the camera's resolution: about 14 pixels in a 640-pixel picture.
TEXT_SHARE = 0.022
REFERENCE_TEXT_PX = 22  # how tall Hershey Simplex text is at font scale 1


def label_style(width: int) -> tuple[float, int, int]:
    """Font scale, line thickness and padding for labels on a picture this wide."""
    scale = max(0.45, width * TEXT_SHARE / REFERENCE_TEXT_PX)
    thickness = max(1, round(scale * 1.6))
    padding = max(3, round(scale * 6))
    return scale, thickness, padding


NAME_MAX = 24  # longer names are shortened, ending in "..."
QUICK_LOOK = "Unsaved photo"
NO_LETTERS = "Possible match"  # when the picture can't draw the name's letters


def _rounded(percent: float) -> int:
    return math.floor(percent + 0.5)


def score_text(score: float, threshold: float) -> str:
    """The score as the app shows it: "71%". If it would round to the same number as the
    level needed but isn't equal to it, with one decimal ("36.4%")."""
    s, t = score * 100, threshold * 100
    decimals = 1 if _rounded(s) == _rounded(t) and score != threshold else 0
    text = f"{s:.{decimals}f}"
    return f"{text.removeprefix('-') if float(text) == 0 else text}%"


def drawable(text: str) -> bool:
    """The live view's font draws only plain letters, digits and punctuation (ASCII)."""
    return all(32 <= ord(c) < 127 for c in text)


def short_name(name: str, limit: int = NAME_MAX) -> str:
    name = " ".join(name.split())
    return name if len(name) <= limit else name[: limit - 3].rstrip() + "..."


def match_label(
    template_id: str, score: float, threshold: float, names: Mapping[str, str]
) -> str | None:
    """The label under a matching face, or None if the person was removed (then the face is
    drawn like any other)."""
    percent = score_text(score, threshold)
    if template_id.startswith("QS-"):
        return f"{QUICK_LOOK}? {percent}"
    name = names.get(template_id)
    if name is None:
        return None
    name = short_name(name)
    if not name or not drawable(name):
        return f"{NO_LETTERS} {percent}"
    return f"{name}? {percent}"


Labeller = Callable[[FaceDecision], str | None]


def annotate(
    image: np.ndarray, decisions: list[FaceDecision], label_for: Labeller | None = None
) -> np.ndarray:
    """`label_for` names a matching face; without it the label is "Possible match"."""
    out = image.copy()
    height, width = out.shape[:2]
    scale, thickness, padding = label_style(width)
    for d in decisions:
        x1, y1, x2, y2 = d.face.bbox
        label = (label_for(d) if label_for else NO_LETTERS) if d.candidate else None
        candidate = label is not None
        if candidate:
            colour = CANDIDATE
        elif d.low_quality:
            colour, label = LOW_QUALITY, f"#{d.track_id} LOW QUALITY"
        else:
            colour, label = TRACKED, f"#{d.track_id}"
        line = max(1, round(scale * (2.2 if candidate else 1.1)))
        cv2.rectangle(out, (x1, y1), (x2, y2), colour, line)
        text_scale = scale
        (tw, th), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, text_scale, thickness)
        if tw + 2 * padding > width:  # a long label on a narrow picture: smaller, still whole
            text_scale = scale * (width - 2 * padding) / (tw + 1)
            (tw, th), baseline = cv2.getTextSize(
                label, cv2.FONT_HERSHEY_SIMPLEX, text_scale, thickness
            )
        box_h = th + baseline + 2 * padding
        # Below the face: the label never covers it. Only a face at the very bottom of the
        # picture has its label pulled up to stay inside the picture.
        top = min(height - box_h, y2 + line + 1)
        left = max(0, min(x1, width - tw - 2 * padding))
        cv2.rectangle(
            out, (left, top), (left + tw + 2 * padding, top + box_h),
            colour if candidate else VOID, -1,
        )  # fmt: skip
        text_colour = CANDIDATE_TEXT if candidate else colour
        cv2.putText(
            out, label, (left + padding, top + padding + th), cv2.FONT_HERSHEY_SIMPLEX,
            text_scale, text_colour, thickness, cv2.LINE_AA,
        )  # fmt: skip
    return out


def to_jpeg(image: np.ndarray, max_width: int = MAX_WIDTH) -> bytes:
    h, w = image.shape[:2]
    if w > max_width:
        image = cv2.resize(image, (max_width, int(h * max_width / w)))
    ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return encoded.tobytes() if ok else b""
