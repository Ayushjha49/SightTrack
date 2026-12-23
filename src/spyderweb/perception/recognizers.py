"""Face embedding models behind one interface.

Every recognizer takes 112x112 BGR crops aligned with the same 5-point ArcFace
template (insightface `norm_crop`) and returns unit-norm embeddings.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import cv2
import numpy as np
import onnxruntime as ort

COREML = "CoreMLExecutionProvider"


def onnx_session(path: Path, providers: list[str]) -> ort.InferenceSession:
    """ONNX Runtime session whose CoreML compilation is cached next to the model.

    Without a cache directory CoreML compiles the model into a new temporary
    folder on every start (~170 MB each for ArcFace) and never deletes it.
    """
    configured: list = []
    for provider in providers:
        if provider == COREML:
            cache = path.parent / ".coreml-cache" / path.stem
            cache.mkdir(parents=True, exist_ok=True)
            configured.append((COREML, {"ModelCacheDirectory": str(cache)}))
        else:
            configured.append(provider)
    return ort.InferenceSession(str(path), providers=configured)


def _normalise(vectors: np.ndarray) -> np.ndarray:
    vectors = vectors.astype(np.float32).reshape(len(vectors), -1)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


class Recognizer(Protocol):
    name: str
    dim: int
    backend: str  # where inference runs, for display

    def embed(self, crops: list[np.ndarray]) -> np.ndarray:
        """(N, dim) unit-norm embeddings for N aligned crops."""
        ...


class ArcFaceRecognizer:
    """InsightFace ArcFace ONNX (RGB input, (x - 127.5) / 127.5)."""

    def __init__(self, path: Path, providers: list[str], name: str = "arcface_r50"):
        from insightface.model_zoo.arcface_onnx import ArcFaceONNX

        self.name = name
        self._model = ArcFaceONNX(model_file=str(path), session=onnx_session(path, providers))
        self._model.prepare(ctx_id=0)
        self.dim = int(self._model.output_shape[1])
        self.backend = self._model.session.get_providers()[0]

    def embed(self, crops: list[np.ndarray]) -> np.ndarray:
        # One face per call: CoreML recompiles the model whenever the batch size changes
        # (~1.6 s per change on an M2), so mixed 1/2/3-face frames would stall live video.
        return _normalise(np.concatenate([self._model.get_feat([c]) for c in crops]))


class SFaceRecognizer:
    """OpenCV Zoo SFace via cv2.FaceRecognizerSF (128-d)."""

    def __init__(self, path: Path, name: str = "sface"):
        self.name = name
        self._model = cv2.FaceRecognizerSF.create(str(path), "")
        self.dim = 128
        self.backend = "OpenCV DNN (CPU)"

    def embed(self, crops: list[np.ndarray]) -> np.ndarray:
        return _normalise(np.stack([self._model.feature(c).flatten() for c in crops]))


class AdaFaceRecognizer:
    """AdaFace IR-101 exported to ONNX. Official preprocessing: BGR, (x / 255 - 0.5) / 0.5."""

    def __init__(self, path: Path, providers: list[str], name: str = "adaface_ir101"):
        self.name = name
        self._session = onnx_session(path, providers)
        self._input = self._session.get_inputs()[0].name
        self.dim = 512
        self.backend = self._session.get_providers()[0]

    def embed(self, crops: list[np.ndarray]) -> np.ndarray:
        # The exported model takes one face at a time (static shape, fast on CoreML).
        features = [self._session.run(None, {self._input: self._prepare(c)})[0][0] for c in crops]
        return _normalise(np.stack(features))

    @staticmethod
    def _prepare(crop: np.ndarray) -> np.ndarray:
        x = crop.astype(np.float32) / 255.0
        return ((x - 0.5) / 0.5).transpose(2, 0, 1)[None]  # HWC BGR -> 1CHW BGR


def load_recognizer(name: str, path: Path, providers: list[str]) -> Recognizer:
    if name == "arcface_r50":
        return ArcFaceRecognizer(path, providers)
    if name == "sface":
        return SFaceRecognizer(path)
    if name == "adaface_ir101":
        return AdaFaceRecognizer(path, providers)
    raise ValueError(f"Unknown recognition model {name!r}")
