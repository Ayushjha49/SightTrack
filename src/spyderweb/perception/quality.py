"""Face quality score in [0, 1].

PROVISIONAL (ADR-002 pending): a transparent heuristic combining detector
confidence, face size and sharpness. It will be replaced or validated by a
learned FIQA method (CR-FIQA / SER-FIQ) during experiment E4.
"""

from __future__ import annotations

import cv2
import numpy as np

# Interocular distance at which size stops limiting quality. The aligned
# 112x112 ArcFace crop has about 37 px between the eyes.
FULL_SIZE_INTEROCULAR_PX = 32.0
# Laplacian variance at which sharpness stops limiting quality.
FULL_SHARPNESS = 150.0


def interocular_distance(landmarks: np.ndarray) -> float:
    """Distance in pixels between the two eye landmarks (points 0 and 1)."""
    return float(np.linalg.norm(landmarks[0] - landmarks[1]))


def sharpness(aligned_crop: np.ndarray) -> float:
    """Variance of the Laplacian of the grey aligned crop: low means blurry."""
    grey = cv2.cvtColor(aligned_crop, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(grey, cv2.CV_64F).var())


def quality_score(det_score: float, interocular_px: float, crop_sharpness: float) -> float:
    size_term = min(interocular_px / FULL_SIZE_INTEROCULAR_PX, 1.0)
    sharp_term = min(crop_sharpness / FULL_SHARPNESS, 1.0)
    return float(np.clip(det_score * size_term * sharp_term, 0.0, 1.0))
