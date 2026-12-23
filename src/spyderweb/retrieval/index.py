"""Exact cosine-similarity index over unit-norm face embeddings (FAISS inner product)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import faiss
import numpy as np

from spyderweb.types import BBox

INDEX_FILE = "faces.faiss"
RECORDS_FILE = "records.json"


@dataclass(frozen=True)
class FaceRecord:
    """Metadata for one indexed face; `vector_id` is its row in the FAISS index."""

    vector_id: int
    source_id: str
    frame_index: int
    timestamp_s: float
    track_id: int
    bbox: BBox
    quality: float
    interocular_px: float = 0.0
    yaw_deg: float = 0.0


class FaceIndex:
    """Embedding size is taken from the first face added (512 for ArcFace, 128 for SFace)."""

    def __init__(self, dim: int | None = None):
        self.dim = dim
        self._index = self._new(dim) if dim else None
        self.records: list[FaceRecord] = []

    @staticmethod
    def _new(dim: int) -> faiss.Index:
        return faiss.IndexIDMap(faiss.IndexFlatIP(dim))

    def __len__(self) -> int:
        return len(self.records)

    def add(self, embedding: np.ndarray, **metadata) -> FaceRecord:
        vector = np.asarray(embedding, dtype=np.float32).reshape(1, -1)
        if self._index is None:
            self.dim = vector.shape[1]
            self._index = self._new(self.dim)
        elif vector.shape[1] != self.dim:
            raise ValueError(f"embedding has {vector.shape[1]} values; this index holds {self.dim}")
        record = FaceRecord(vector_id=len(self.records), **metadata)
        self._index.add_with_ids(vector, np.array([record.vector_id], dtype=np.int64))
        self.records.append(record)
        return record

    def search(self, query: np.ndarray, k: int) -> list[tuple[float, FaceRecord]]:
        """Top-k (cosine similarity, record) pairs, best first."""
        if not self.records or self._index is None:
            return []
        k = min(k, len(self.records))
        vector = np.asarray(query, dtype=np.float32).reshape(1, self.dim)
        scores, ids = self._index.search(vector, k)
        return [
            (float(s), self.records[i]) for s, i in zip(scores[0], ids[0], strict=True) if i >= 0
        ]

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        if self._index is not None:
            faiss.write_index(self._index, str(folder / INDEX_FILE))
        (folder / RECORDS_FILE).write_text(json.dumps([asdict(r) for r in self.records]))

    @classmethod
    def load(cls, folder: Path) -> FaceIndex:
        index = cls()
        if (folder / INDEX_FILE).exists():
            index._index = faiss.read_index(str(folder / INDEX_FILE))
            index.dim = index._index.d
        rows = json.loads((folder / RECORDS_FILE).read_text())
        index.records = [FaceRecord(**{**r, "bbox": tuple(r["bbox"])}) for r in rows]
        return index
