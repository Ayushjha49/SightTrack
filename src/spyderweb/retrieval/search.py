"""Track-level search: one candidate per person appearance, never one per frame."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from spyderweb.retrieval.index import FaceIndex, FaceRecord
from spyderweb.types import SearchResult, Template, TrackCandidate


def search_tracks(
    indexes: Sequence[FaceIndex],
    template: Template,
    threshold: float,
    top_r: int,
    target_fpir: float,
) -> SearchResult:
    """Rank tracks by their best-matching face; keep those at or above the threshold.

    Every face is scored (exact search) so each track's best frame is found.
    `best_score` is reported even when nothing passes, for the no-match screen.
    """
    best: dict[tuple[str, int], tuple[float, FaceRecord]] = {}
    for index in indexes:
        for score, record in index.search(template.vector, k=len(index)):
            key = (record.source_id, record.track_id)
            if key not in best or score > best[key][0]:
                best[key] = (score, record)

    ranked = sorted(best.values(), key=lambda item: item[0], reverse=True)
    passing = [(s, r) for s, r in ranked if s >= threshold][:top_r]

    return SearchResult(
        search_id=uuid.uuid4().hex[:12],
        template_id=template.template_id,
        model_name=template.model_name,
        threshold=threshold,
        target_fpir=target_fpir,
        faces_searched=sum(len(i) for i in indexes),
        best_score=ranked[0][0] if ranked else None,
        candidates=[
            TrackCandidate(
                source_id=r.source_id,
                track_id=r.track_id,
                best_frame_index=r.frame_index,
                best_timestamp_s=r.timestamp_s,
                score=s,
                quality=r.quality,
                rank=rank,
                bbox=r.bbox,
            )
            for rank, (s, r) in enumerate(passing, start=1)
        ],
    )


def outcome_summary(result: SearchResult) -> str:
    """One line for the activity log."""
    if result.candidates:
        return f"{len(result.candidates)} candidate(s) · best {result.best_score:.2f}"
    closest = result.best_score or 0.0
    return f"No match · {result.faces_searched} faces · closest {closest:.2f}"
