"""Face detection, alignment, quality scoring and embedding.

`FaceDetector` (SCRFD, shared by every model) finds and aligns faces and scores
their quality. `FaceEngine` adds one recognizer. The quality gate runs before
embedding, so rejected faces are never embedded.
"""

from __future__ import annotations

import logging
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import cv2
import numpy as np
import onnxruntime as ort
from insightface.app import FaceAnalysis
from insightface.utils import face_align

from spyderweb.config import Settings
from spyderweb.models import DETECTOR, recognizer_file, require
from spyderweb.perception.quality import interocular_distance, quality_score, sharpness
from spyderweb.perception.recognizers import Recognizer, load_recognizer
from spyderweb.types import BBox

# scikit-image deprecation noise from inside insightface's alignment code.
warnings.filterwarnings("ignore", category=FutureWarning, module="insightface")

logger = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class AlignedFace:
    """A detected face before embedding."""

    bbox: BBox
    landmarks: np.ndarray  # (5, 2): eyes, nose, mouth corners
    det_score: float
    interocular_px: float
    quality: float
    crop: np.ndarray  # 112x112 aligned BGR

    @property
    def area(self) -> int:
        x1, y1, x2, y2 = self.bbox
        return max(0, x2 - x1) * max(0, y2 - y1)


@dataclass(frozen=True)
class DetectedFace:
    bbox: BBox
    landmarks: np.ndarray
    det_score: float
    interocular_px: float
    quality: float
    embedding: np.ndarray | None  # unit norm; None if below the quality gate

    @property
    def area(self) -> int:
        x1, y1, x2, y2 = self.bbox
        return max(0, x2 - x1) * max(0, y2 - y1)


def onnx_providers(device: str) -> list[str]:
    """Pick ONNX Runtime execution providers for a config device value."""
    available = set(ort.get_available_providers())
    preferred = {
        "auto": ["CoreMLExecutionProvider", "CUDAExecutionProvider"],
        "mps": ["CoreMLExecutionProvider"],
        "cuda": ["CUDAExecutionProvider"],
        "cpu": [],
    }[device]
    return [p for p in preferred if p in available] + ["CPUExecutionProvider"]


def with_cpu_fallback(providers: list[str], load: Callable[[list[str]], T]) -> tuple[T, list[str]]:
    """Load with the preferred accelerator; fall back to CPU if it fails (full disk, OS issue)."""
    try:
        return load(providers), providers
    except Exception as error:
        if providers == ["CPUExecutionProvider"]:
            raise
        logger.warning("%s failed (%s); falling back to CPU", providers[0], error)
        return load(["CPUExecutionProvider"]), ["CPUExecutionProvider"]


class FaceDetector:
    def __init__(self, settings: Settings):
        rec = settings.recognition
        models_dir = settings.paths.resolve(settings.paths.models_dir)
        folder = require(models_dir, DETECTOR).parent

        def load(providers: list[str]) -> FaceAnalysis:
            app = FaceAnalysis(name=str(folder), allowed_modules=["detection"], providers=providers)
            app.prepare(ctx_id=0, det_thresh=rec.det_threshold, det_size=(rec.det_size,) * 2)
            return app

        app, self.providers = with_cpu_fallback(onnx_providers(settings.device), load)
        self._model = app.det_model

    def detect(self, image: np.ndarray) -> list[AlignedFace]:
        boxes, landmarks = self._model.detect(image, max_num=0)
        if landmarks is None:
            return []
        faces = []
        for box, kps in zip(boxes, landmarks, strict=True):
            crop = face_align.norm_crop(image, landmark=kps)
            iod = interocular_distance(kps)
            faces.append(
                AlignedFace(
                    bbox=tuple(int(round(v)) for v in box[:4]),
                    landmarks=kps,
                    det_score=float(box[4]),
                    interocular_px=iod,
                    quality=quality_score(float(box[4]), iod, sharpness(crop)),
                    crop=crop,
                )
            )
        return faces


class FaceEngine:
    """Detector + one recognizer. Pass `detector` to share it between several engines."""

    def __init__(
        self,
        settings: Settings,
        model: str | None = None,
        detector: FaceDetector | None = None,
    ):
        self.model_name = model or settings.recognition.model
        self.quality_gate = settings.recognition.quality_gate
        self.detector = detector or FaceDetector(settings)
        path = require(
            settings.paths.resolve(settings.paths.models_dir), recognizer_file(self.model_name)
        )

        def load(providers: list[str]) -> Recognizer:
            return load_recognizer(self.model_name, path, providers)

        self.recognizer, _ = with_cpu_fallback(self.detector.providers, load)

    @property
    def dim(self) -> int:
        return self.recognizer.dim

    def analyze(self, image: np.ndarray, quality_gate: float | None = None) -> list[DetectedFace]:
        """Detect every face in a BGR image; embed those that pass the quality gate."""
        return self.embed_faces(self.detector.detect(image), quality_gate)

    def embed_faces(
        self, faces: list[AlignedFace], quality_gate: float | None = None
    ) -> list[DetectedFace]:
        gate = self.quality_gate if quality_gate is None else quality_gate
        passing = [f for f in faces if f.quality >= gate]
        vectors = self.recognizer.embed([f.crop for f in passing]) if passing else []
        by_id = {id(f): v for f, v in zip(passing, vectors, strict=True)}
        return [
            DetectedFace(
                bbox=f.bbox,
                landmarks=f.landmarks,
                det_score=f.det_score,
                interocular_px=f.interocular_px,
                quality=f.quality,
                embedding=by_id.get(id(f)),
            )
            for f in faces
        ]

    def embed_crop(self, aligned_crop: np.ndarray) -> np.ndarray:
        """Unit-norm embedding of one 112x112 aligned BGR face crop."""
        return self.recognizer.embed([aligned_crop])[0]

    def largest_face(self, image: np.ndarray) -> DetectedFace | None:
        """The biggest face in the image, embedded regardless of the quality gate."""
        faces = self.analyze(image, quality_gate=0.0)
        return max(faces, key=lambda f: f.area, default=None)


def load_image(path: Path) -> np.ndarray:
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(f"Could not read image: {path}")
    return image
