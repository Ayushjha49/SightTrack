"""TinyFace: natively low-resolution face identification benchmark (experiment E5).

Expected layout after downloading and extracting TinyFace into data/benchmarks/tinyface:

    Testing_Set/Probe/<identity>_<n>.jpg
    Testing_Set/Gallery_Match/<identity>_<n>.jpg
    Testing_Set/Gallery_Distractor/*.jpg

Images are already tiny face crops (~20 px), too small to detect again, so they
are resized to 112x112 and embedded directly (no detection or alignment). The
same applies to every model, so the comparison stays fair.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from spyderweb.evaluation.gallery import PHOTO_SUFFIXES
from spyderweb.perception.recognizers import Recognizer

BATCH = 64


@dataclass(frozen=True)
class TinyFaceSet:
    probes: list[Path]
    gallery_match: list[Path]
    distractors: list[Path]


def identity_of(path: Path) -> str:
    return path.stem.split("_")[0]


def _images(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in PHOTO_SUFFIXES)


def load_tinyface(root: Path, max_distractors: int | None = None) -> TinyFaceSet:
    testing = root / "Testing_Set"
    distractors = _images(testing / "Gallery_Distractor")
    if max_distractors is not None:
        distractors = distractors[:max_distractors]
    return TinyFaceSet(_images(testing / "Probe"), _images(testing / "Gallery_Match"), distractors)


def embed_crops(recognizer: Recognizer, paths: list[Path]) -> np.ndarray:
    vectors = []
    for start in range(0, len(paths), BATCH):
        crops = []
        for p in paths[start : start + BATCH]:
            image = cv2.imread(str(p))
            crops.append(cv2.resize(image, (112, 112), interpolation=cv2.INTER_CUBIC))
        vectors.append(recognizer.embed(crops))
    return np.concatenate(vectors) if vectors else np.zeros((0, recognizer.dim), np.float32)


def identification_cmc(recognizer: Recognizer, data: TinyFaceSet, max_rank: int = 20) -> np.ndarray:
    """Closed-set CMC (the standard TinyFace protocol): probes vs match + distractor gallery.

    Rank of a probe = position of its best-scoring same-identity gallery image.
    """
    gallery_paths = data.gallery_match + data.distractors
    gallery = embed_crops(recognizer, gallery_paths)
    labels = np.array([identity_of(p) for p in data.gallery_match] + [""] * len(data.distractors))
    probes = embed_crops(recognizer, data.probes)

    ranks = []
    for vector, path in zip(probes, data.probes, strict=True):
        scores = gallery @ vector
        order = np.argsort(-scores)
        hits = np.nonzero(labels[order] == identity_of(path))[0]
        ranks.append(hits[0] + 1 if hits.size else np.inf)
    ranks = np.array(ranks)
    return np.array([(ranks <= r).mean() for r in range(1, max_rank + 1)])
