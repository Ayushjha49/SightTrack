"""QMUL-SurvFace open-set identification: native surveillance faces, model comparison
and threshold calibration.

Expected layout after downloading and extracting QMUL-SurvFace-v1.zip into
data/benchmarks/survface:

    QMUL-SurvFace/Face_Identification_Test_Set/gallery/<id>_<cam>_<n>.jpg
    QMUL-SurvFace/Face_Identification_Test_Set/mated_probe/<id>_<cam>_<n>.jpg
    QMUL-SurvFace/Face_Identification_Test_Set/unmated_probe/<id>_<cam>_<n>.jpg

Protocol (as the official evaluation code): one template per gallery identity
(mean of its image features); every probe is searched against all templates.
Mated probes have their identity in the gallery, unmated probes do not.

Faces are ~24 px and unaligned; the detector finds landmarks on only about a third
of them, so crops are resized to 112x112 and embedded directly, the same for every
model (as for TinyFace).

Calibration: identities are split in half (validation / test) by a stable hash.
The threshold for a target FPIR is set on the validation half's unmated probes and
checked on the test half, so the reported FPIR is honest, not fitted.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from spyderweb.evaluation.tinyface import embed_crops
from spyderweb.perception.recognizers import Recognizer

SETS = ("gallery", "mated_probe", "unmated_probe")
MAX_RANK = 20


def identity_of(path: Path) -> str:
    return path.name.split("_")[0]


def is_validation(identity: str) -> bool:
    """Stable 50/50 split of identities (same on every machine and run)."""
    return zlib.crc32(identity.encode()) % 2 == 0


@dataclass(frozen=True)
class SurvFaceSet:
    gallery: list[Path]
    mated: list[Path]
    unmated: list[Path]


def load_survface(root: Path, limit: int | None = None) -> SurvFaceSet:
    """`limit` keeps about that many gallery identities (and their probes) for a quick run."""
    base = root / "QMUL-SurvFace" / "Face_Identification_Test_Set"
    if not base.exists():
        base = root / "Face_Identification_Test_Set"
    gallery, mated, unmated = (sorted((base / name).glob("*.jpg")) for name in SETS)
    if limit:
        ids = sorted({identity_of(p) for p in gallery})
        keep = set(ids[:: max(1, len(ids) // limit)])
        gallery = [p for p in gallery if identity_of(p) in keep]
        mated = [p for p in mated if identity_of(p) in keep]
        unmated = unmated[:: max(1, len(unmated) // (limit * 20))]
    return SurvFaceSet(gallery, mated, unmated)


def cached_embeddings(
    recognizer: Recognizer,
    paths: list[Path],
    cache: Path,
    progress: Callable[[str], None] = print,
) -> np.ndarray:
    """Embed once and keep the matrix on disk (a full run takes tens of minutes)."""
    if cache.exists():
        vectors = np.load(cache)
        if len(vectors) == len(paths):
            return vectors
    progress(f"  embedding {len(paths)} faces → {cache.name}")
    vectors = embed_crops(recognizer, paths).astype(np.float32)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.save(cache, vectors)
    return vectors


@dataclass(frozen=True)
class Scores:
    """Per-probe results of searching every gallery template."""

    mated_rank: np.ndarray  # rank of the true identity's template (1 = best)
    mated_true: np.ndarray  # similarity to the true template
    mated_validation: np.ndarray  # bool: probe identity in the validation half
    unmated_best: np.ndarray  # best similarity to any template (a would-be false alarm)
    unmated_validation: np.ndarray


def templates(gallery: np.ndarray, ids: list[str]) -> tuple[list[str], np.ndarray]:
    """Mean feature per identity, re-normalised (official construct_template + L2)."""
    labels = np.array(ids)
    unique = sorted(set(ids))
    rows = np.stack([gallery[labels == u].mean(axis=0) for u in unique])
    return unique, rows / np.linalg.norm(rows, axis=1, keepdims=True)


def search(
    data: SurvFaceSet, gallery: np.ndarray, mated: np.ndarray, unmated: np.ndarray
) -> Scores:
    ids, matrix = templates(gallery, [identity_of(p) for p in data.gallery])
    column = {identity: i for i, identity in enumerate(ids)}
    true_col = np.array([column[identity_of(p)] for p in data.mated])

    ranks, trues = [], []
    for start in range(0, len(mated), 4096):
        sims = mated[start : start + 4096] @ matrix.T
        true = sims[np.arange(len(sims)), true_col[start : start + 4096]]
        ranks.append(1 + (sims > true[:, None]).sum(axis=1))
        trues.append(true)
    best = np.concatenate(
        [(unmated[s : s + 4096] @ matrix.T).max(axis=1) for s in range(0, len(unmated), 4096)]
    )
    return Scores(
        mated_rank=np.concatenate(ranks),
        mated_true=np.concatenate(trues),
        mated_validation=np.array([is_validation(identity_of(p)) for p in data.mated]),
        unmated_best=best,
        unmated_validation=np.array([is_validation(identity_of(p)) for p in data.unmated]),
    )


def threshold_at(unmated_best: np.ndarray, fpir: float) -> float:
    """Smallest threshold whose FPIR on these searches is <= fpir (same rule as the app)."""
    quantile = float(np.quantile(unmated_best, 1 - fpir, method="higher"))
    return float(np.nextafter(quantile, np.inf))


def fnir(scores: Scores, tau: float, rank: int, mask: np.ndarray | None = None) -> float:
    hit = (scores.mated_rank <= rank) & (scores.mated_true >= tau)
    return float(1 - (hit[mask] if mask is not None else hit).mean())


def tpir_curve(scores: Scores, rank: int = MAX_RANK, points: int = 200):
    """(FPIR, TPIR) pairs over a sweep of thresholds, on all probes (official curve)."""
    taus = np.quantile(scores.unmated_best, np.linspace(0, 1, points))
    fpirs = np.array([(scores.unmated_best >= t).mean() for t in taus])
    tpirs = np.array([1 - fnir(scores, t, rank) for t in taus])
    return fpirs, tpirs


def cmc(scores: Scores, max_rank: int = MAX_RANK) -> np.ndarray:
    return np.array([(scores.mated_rank <= r).mean() for r in range(1, max_rank + 1)])
