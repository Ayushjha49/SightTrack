"""Turn one (or a few) reference photos into a single unit-norm face template.

The aligned face is expanded into K augmented views that mimic surveillance
conditions, each is embedded, and the template is the normalised mean
(WORKFLOW §6.4, proposal eq. 4.2). K=1 is the plain one-shot baseline.
"""

from __future__ import annotations

from collections.abc import Callable

import cv2
import numpy as np
from insightface.utils import face_align

from spyderweb.perception.engine import FaceEngine
from spyderweb.types import Template

View = Callable[[np.ndarray], np.ndarray]


def _rotate(degrees: float) -> View:
    def apply(crop: np.ndarray) -> np.ndarray:
        h, w = crop.shape[:2]
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.0)
        return cv2.warpAffine(crop, matrix, (w, h), borderMode=cv2.BORDER_REFLECT)

    return apply


def _brightness(gain: float) -> View:
    return lambda crop: cv2.convertScaleAbs(crop, alpha=gain, beta=0)


def _blur(sigma: float) -> View:
    return lambda crop: cv2.GaussianBlur(crop, (0, 0), sigma)


def _downscale(factor: float) -> View:
    def apply(crop: np.ndarray) -> np.ndarray:
        h, w = crop.shape[:2]
        small = cv2.resize(crop, (int(w * factor), int(h * factor)), interpolation=cv2.INTER_AREA)
        return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)

    return apply


# Order matters: the first K are used. View 0 is always the untouched crop.
VIEWS: list[View] = [
    lambda crop: crop,
    _downscale(0.5),
    _blur(1.0),
    _brightness(0.6),
    _rotate(-8),
    _rotate(8),
    _downscale(0.25),
    _brightness(1.3),
    _blur(1.5),
    lambda crop: cv2.flip(crop, 1),
]


def augmented_views(crop: np.ndarray, k: int) -> list[np.ndarray]:
    """The first k views of an aligned crop (cycling through VIEWS if k is larger)."""
    return [VIEWS[i % len(VIEWS)](crop) for i in range(k)]


class NoFaceError(ValueError):
    pass


def build_template(
    engine: FaceEngine,
    images: list[np.ndarray],
    k_views: int,
    template_id: str,
    model_name: str,
) -> tuple[Template, float]:
    """Return the template and the mean reference-photo quality."""
    vectors, qualities = [], []
    for i, image in enumerate(images):
        face = engine.largest_face(image)
        if face is None:
            raise NoFaceError(f"No face found in reference photo {i + 1}")
        vectors.extend(_views(engine, image, face.landmarks, k_views))
        qualities.append(face.quality)
    return _template(vectors, template_id, model_name, len(images), k_views), float(
        np.mean(qualities)
    )


def template_from_face(
    engine: FaceEngine,
    image: np.ndarray,
    landmarks: np.ndarray,
    k_views: int,
    template_id: str,
    model_name: str,
) -> Template:
    """A template from one chosen face of a photo (its landmarks), when it has several."""
    return _template(_views(engine, image, landmarks, k_views), template_id, model_name, 1, k_views)


def _views(engine: FaceEngine, image: np.ndarray, landmarks: np.ndarray, k_views: int) -> list:
    crop = face_align.norm_crop(image, landmark=landmarks)
    return [engine.embed_crop(view) for view in augmented_views(crop, k_views)]


def _template(vectors: list, template_id: str, model_name: str, n_photos: int, k_views: int):
    mean = np.mean(vectors, axis=0)
    return Template(
        template_id=template_id,
        model_name=model_name,
        n_photos=n_photos,
        k_views=k_views,
        vector=(mean / np.linalg.norm(mean)).astype(np.float32),
    )
