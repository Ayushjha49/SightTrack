"""Appearance description for candidate matches (WORKFLOW §8.2, ADR-003).

Hard rule: descriptions exist only for candidates at or above the match
threshold — `describe()` refuses anything below it, so a weak match never
gains narrative detail that would lend it credibility.

Method (transparent, no download): the person region is estimated from the face
box (fixed body-to-face ratios); the dominant colour of the upper and lower
clothing regions is found by k-means in Lab space and named. Confidence is the
dominant cluster's share × how much of the region is inside the frame. A
learned pedestrian-attribute model can replace `ColourAttributes` behind the
same `describe()` interface.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from spyderweb.types import BBox

# Body layout relative to the face height h and width w (typical standing adult).
BODY_WIDTH_FACES = 3.0
UPPER_FROM, UPPER_TO = 1.2, 3.8  # face heights below the top of the face
LOWER_FROM, LOWER_TO = 4.2, 7.2
MIN_VISIBLE = 0.4  # skip a region if less than this fraction is inside the frame
MIN_CONFIDENCE = 0.35  # hide attributes below this (proposal: show confidence, hide weak ones)


@dataclass(frozen=True)
class Attribute:
    label: str
    confidence: float


class BelowThresholdError(ValueError):
    """Raised when a description is requested for a non-candidate."""


def _region(shape: tuple[int, ...], face: BBox, top: float, bottom: float) -> tuple[BBox, float]:
    """Clothing region box (clipped to the frame) and the fraction of it that is visible."""
    h_img, w_img = shape[:2]
    x1, y1, x2, y2 = face
    fw, fh = x2 - x1, y2 - y1
    cx = (x1 + x2) / 2
    wanted = (
        int(cx - BODY_WIDTH_FACES * fw / 2),
        int(y1 + top * fh),
        int(cx + BODY_WIDTH_FACES * fw / 2),
        int(y1 + bottom * fh),
    )
    clipped = (
        max(0, wanted[0]),
        max(0, wanted[1]),
        min(w_img, wanted[2]),
        min(h_img, wanted[3]),
    )
    area = max(1, (wanted[2] - wanted[0]) * (wanted[3] - wanted[1]))
    visible = max(0, clipped[2] - clipped[0]) * max(0, clipped[3] - clipped[1])
    return clipped, visible / area


def colour_name(bgr: np.ndarray) -> str:
    """Plain colour word for one BGR colour."""
    hsv = cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2HSV)[0, 0]
    hue, sat, val = int(hsv[0]) * 2, int(hsv[1]), int(hsv[2])  # hue in degrees
    if val < 50:
        return "black"
    if sat < 40:
        return "white" if val > 200 else "grey"
    if hue < 15 or hue >= 345:
        return "red" if val > 90 else "brown"
    if hue < 40:
        return "orange" if val > 150 else "brown"
    if hue < 70:
        return "yellow"
    if hue < 165:
        return "green"
    if hue < 255:
        return "blue"
    if hue < 290:
        return "purple"
    return "pink"


def dominant_colour(pixels: np.ndarray, k: int = 3) -> tuple[np.ndarray, float]:
    """Most common colour cluster (BGR) and its share of the pixels."""
    sample = pixels.reshape(-1, 3)
    if len(sample) > 4000:
        sample = sample[np.random.default_rng(0).choice(len(sample), 4000, replace=False)]
    lab = (
        cv2.cvtColor(sample.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    )
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, labels, centres = cv2.kmeans(lab, k, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
    counts = np.bincount(labels.flatten(), minlength=k)
    best = int(np.argmax(counts))
    centre_bgr = cv2.cvtColor(centres[best].reshape(1, 1, 3).astype(np.uint8), cv2.COLOR_LAB2BGR)
    return centre_bgr[0, 0], float(counts[best] / counts.sum())


class ColourAttributes:
    name = "colour-heuristic-v1"

    def describe(
        self, frame: np.ndarray, face: BBox, score: float, threshold: float
    ) -> list[Attribute]:
        if score < threshold:
            raise BelowThresholdError(
                f"score {score:.2f} is below the threshold {threshold:.2f}; no description"
            )
        attributes = []
        for part, (top, bottom) in (
            ("upper clothing", (UPPER_FROM, UPPER_TO)),
            ("lower clothing", (LOWER_FROM, LOWER_TO)),
        ):
            (x1, y1, x2, y2), visible = _region(frame.shape, face, top, bottom)
            if visible < MIN_VISIBLE or x2 - x1 < 4 or y2 - y1 < 4:
                continue
            colour, share = dominant_colour(frame[y1:y2, x1:x2])
            confidence = round(share * min(1.0, visible), 2)
            if confidence >= MIN_CONFIDENCE:
                attributes.append(Attribute(f"{colour_name(colour)} {part}", confidence))
        return attributes
