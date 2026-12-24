"""Data contracts shared between pipeline stages (see documentation/WORKFLOW.md §5)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

BBox = tuple[int, int, int, int]  # x1, y1, x2, y2 in original frame pixels


@dataclass(frozen=True)
class Frame:
    source_id: str
    index: int
    timestamp_s: float
    image: np.ndarray  # BGR uint8


@dataclass(frozen=True)
class FaceObservation:
    source_id: str
    frame_index: int
    timestamp_s: float
    track_id: int
    bbox: BBox
    landmarks: np.ndarray  # (5, 2)
    det_score: float
    interocular_px: float
    quality: float


@dataclass(frozen=True)
class Template:
    template_id: str  # subject id or quick-scan id
    model_name: str
    n_photos: int
    k_views: int
    vector: np.ndarray  # (512,), unit norm


@dataclass(frozen=True)
class TrackCandidate:
    source_id: str
    track_id: int
    best_frame_index: int
    best_timestamp_s: float
    score: float  # max cosine similarity over the track's frames
    quality: float
    rank: int
    bbox: BBox = (0, 0, 0, 0)  # face box in the best frame
    start_s: float | None = None  # first and last face of the track, if known
    end_s: float | None = None


@dataclass(frozen=True)
class Appearance:
    """Matches in one video less than APPEARANCE_GAP_S apart: one person passing by, so
    one card. Every match stays in `members`, since another person could be among them."""

    source_id: str
    start_s: float
    end_s: float
    best: TrackCandidate  # its highest score: the card's picture
    members: tuple[TrackCandidate, ...]  # by the time of each one's picture


@dataclass(frozen=True)
class SearchResult:
    search_id: str
    template_id: str
    model_name: str
    threshold: float
    target_fpir: float
    faces_searched: int
    best_score: float | None = None  # closest face overall, even when below threshold
    candidates: list[TrackCandidate] = field(default_factory=list)  # every match, best first
    limit: int = 20  # how many appearances are shown at first (matching.top_r)

    @property
    def is_no_match(self) -> bool:
        return not self.candidates
