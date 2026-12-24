"""Track-level search: one candidate per person appearance, never one per frame."""

from __future__ import annotations

import math
import uuid
from collections.abc import Sequence

from spyderweb.retrieval.index import FaceIndex, FaceRecord
from spyderweb.types import Appearance, SearchResult, Template, TrackCandidate

# Matches in the same video less than this far apart are one appearance.
APPEARANCE_GAP_S = 5.0


def search_tracks(
    indexes: Sequence[FaceIndex],
    template: Template,
    threshold: float,
    top_r: int,
    target_fpir: float,
) -> SearchResult:
    """Rank tracks by their best-matching face; keep every one at or above the threshold.

    Every face is scored (exact search) so each track's best frame is found. All matches
    are grouped into appearances first; `top_r` then limits the appearances shown at first
    (best score first), never the matches inside one, so none is ever dropped.
    `best_score` is reported even when nothing passes, for the no-match screen.
    """
    best: dict[tuple[str, int], tuple[float, FaceRecord]] = {}
    span: dict[tuple[str, int], tuple[float, float]] = {}
    for index in indexes:
        for score, record in index.search(template.vector, k=len(index)):
            key = (record.source_id, record.track_id)
            if key not in best or score > best[key][0]:
                best[key] = (score, record)
            first, last = span.get(key, (record.timestamp_s, record.timestamp_s))
            span[key] = (min(first, record.timestamp_s), max(last, record.timestamp_s))

    ranked = sorted(best.values(), key=lambda item: item[0], reverse=True)
    passing = [(s, r) for s, r in ranked if s >= threshold]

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
                start_s=span[(r.source_id, r.track_id)][0],
                end_s=span[(r.source_id, r.track_id)][1],
            )
            for rank, (s, r) in enumerate(passing, start=1)
        ],
        limit=top_r,
    )


def _span(c: TrackCandidate) -> tuple[float, float]:
    start = c.best_timestamp_s if c.start_s is None else c.start_s
    end = c.best_timestamp_s if c.end_s is None else c.end_s
    return start, max(start, end)


def group_appearances(
    candidates: Sequence[TrackCandidate], gap_s: float = APPEARANCE_GAP_S
) -> list[Appearance]:
    """Matches in the same video less than `gap_s` apart (from one's end to the next one's
    start) become one appearance. Best score first. Matching itself doesn't change."""
    groups: list[list[TrackCandidate]] = []
    for video in dict.fromkeys(c.source_id for c in candidates):
        in_video = sorted(
            (c for c in candidates if c.source_id == video), key=lambda c: (*_span(c), c.rank)
        )
        end = -math.inf  # where the current appearance ends so far
        for c in in_video:
            start, finish = _span(c)
            if start - end < gap_s:
                groups[-1].append(c)
            else:
                groups.append([c])
            end = max(end, finish)
    appearances = [
        Appearance(
            source_id=g[0].source_id,
            start_s=min(_span(c)[0] for c in g),
            end_s=max(_span(c)[1] for c in g),
            best=max(g, key=lambda c: (c.score, -c.rank)),
            members=tuple(sorted(g, key=lambda c: (c.best_timestamp_s, c.rank))),
        )
        for g in groups
    ]
    return sorted(appearances, key=lambda a: (-a.best.score, a.best.rank))


def percent(score: float) -> str:
    """The score as people read it: 0.52 is "52%"."""
    return f"{math.floor(score * 100 + 0.5)}%"


def outcome_summary(result: SearchResult) -> str:
    """One line for the activity log. Counts every appearance, also those not shown at first."""
    if result.candidates and result.best_score is not None:
        count = len(group_appearances(result.candidates))
        return f"{count} appearance(s) · best {percent(result.best_score)}"
    closest = result.best_score or 0.0
    return f"No match · {result.faces_searched} faces · closest {percent(closest)}"
