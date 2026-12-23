"""Alert evidence: the best face crop and one context frame.

Nothing else from live video is ever written to disk.
"""

from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from spyderweb.types import BBox

CONTEXT_MAX_WIDTH = 1280
FACE_MARGIN = 0.4
JPEG_QUALITY = 90


def evidence_dir(root: Path, alert_id: str) -> Path:
    return root / alert_id


def next_free_alert_number(root: Path, database_next: int) -> int:
    """The next alert number that neither the database nor an evidence folder has used.

    With a new or replaced database, numbering would restart at ALT-0001 and a new alert
    would write into (and be shown with) an older alert's evidence folder.
    """
    highest = 0
    if root.exists():
        for folder in root.iterdir():
            match = re.fullmatch(r"ALT-(\d+)", folder.name)
            if match:
                highest = max(highest, int(match.group(1)))
    return max(database_next, highest + 1)


def save_evidence(root: Path, alert_id: str, image: np.ndarray, bbox: BBox) -> Path:
    """Write face.jpg (padded crop) and frame.jpg (downscaled full frame), replacing older ones."""
    folder = evidence_dir(root, alert_id)
    folder.mkdir(parents=True, exist_ok=True)

    h, w = image.shape[:2]
    x1, y1, x2, y2 = bbox
    mx, my = int((x2 - x1) * FACE_MARGIN), int((y2 - y1) * FACE_MARGIN)
    face = image[max(0, y1 - my) : min(h, y2 + my), max(0, x1 - mx) : min(w, x2 + mx)]

    frame = image
    if w > CONTEXT_MAX_WIDTH:
        frame = cv2.resize(image, (CONTEXT_MAX_WIDTH, int(h * CONTEXT_MAX_WIDTH / w)))

    params = [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]
    cv2.imwrite(str(folder / "face.jpg"), face, params)
    cv2.imwrite(str(folder / "frame.jpg"), frame, params)
    return folder
