"""Open-set search protocol used by calibration and every experiment (WORKFLOW §9.1).

Gallery = indexed clips of the split's gallery volunteers.
Mated probes = those volunteers' reference photos.
Non-mated probes = reference photos of withheld volunteers + distractor photos.
Each probe is searched against the whole gallery; tracks are ranked by score.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from spyderweb.config import Settings
from spyderweb.enrolment.template import NoFaceError, build_template
from spyderweb.evaluation.degradation import Degradation
from spyderweb.evaluation.gallery import Split, Volunteer
from spyderweb.evaluation.metrics import SearchOutcome
from spyderweb.perception.engine import FaceEngine, load_image
from spyderweb.retrieval.index import FaceIndex, FaceRecord
from spyderweb.retrieval.indexing import load_or_index


@dataclass(frozen=True)
class Probe:
    probe_id: str
    photos: tuple[Path, ...]  # one photo = one-shot; more = multi-photo enrolment (E3b)
    identity: str | None  # volunteer id, or None for a distractor
    subgroup: dict[str, str]


@dataclass(frozen=True)
class GalleryEntry:
    identity: str
    clip: Path
    index: FaceIndex


@dataclass(frozen=True)
class RankedTrack:
    score: float
    identity: str
    record: FaceRecord


ProgressFn = Callable[[str, float], None]


def probes_for(
    volunteers: Sequence[Volunteer],
    split: Split,
    part: str,
    distractors: Sequence[Path] = (),
    photos_per_probe: int = 1,
) -> list[Probe]:
    """Mated probes (gallery volunteers), then non-mated (withheld volunteers + distractors)."""
    chosen = split.part(part)
    by_id = {v.identity: v for v in volunteers}
    probes = [
        Probe(
            f"{vid}:ref", tuple(by_id[vid].references[:photos_per_probe]), vid, by_id[vid].subgroup
        )
        for vid in chosen.gallery + chosen.withheld
        if vid in by_id
    ]
    probes += [Probe(f"distractor:{p.stem}", (p,), None, {}) for p in distractors]
    return probes


def build_gallery(
    engine: FaceEngine,
    volunteers: Sequence[Volunteer],
    identities: Sequence[str],
    settings: Settings,
    degradation_for: Callable[[Path], Degradation | None] | None = None,
    progress: ProgressFn | None = None,
) -> list[GalleryEntry]:
    """Index every clip of the given volunteers (cached per model and degradation)."""
    wanted = set(identities)
    clips = [c for v in volunteers if v.identity in wanted for c in v.clips]
    entries = []
    for i, clip in enumerate(clips):
        degradation = degradation_for(clip.path) if degradation_for else None
        index, _ = load_or_index(engine, clip.path, settings, degradation=degradation)
        entries.append(GalleryEntry(clip.identity, clip.path, index))
        if progress:
            progress(clip.path.name, (i + 1) / len(clips))
    return entries


def rank_tracks(gallery: Sequence[GalleryEntry], vector: np.ndarray) -> list[RankedTrack]:
    """Best face per track across the whole gallery, highest score first."""
    best: dict[tuple[str, int], RankedTrack] = {}
    for entry in gallery:
        for score, record in entry.index.search(vector, k=len(entry.index)):
            key = (str(entry.clip), record.track_id)
            if key not in best or score > best[key].score:
                best[key] = RankedTrack(score, entry.identity, record)
    return sorted(best.values(), key=lambda t: t.score, reverse=True)


def outcome_for(probe: Probe, ranked: list[RankedTrack], gallery_ids: set[str]) -> SearchOutcome:
    mated = probe.identity is not None and probe.identity in gallery_ids
    best = ranked[0].score if ranked else None
    if not mated:
        return SearchOutcome(probe.probe_id, False, best, subgroup=probe.subgroup)
    for rank, track in enumerate(ranked, start=1):
        if track.identity == probe.identity:
            return SearchOutcome(
                probe.probe_id,
                True,
                best,
                true_rank=rank,
                true_score=track.score,
                probe_quality=track.record.quality,
                true_yaw_deg=track.record.yaw_deg,
                subgroup=probe.subgroup,
            )
    return SearchOutcome(probe.probe_id, True, best, subgroup=probe.subgroup)


@dataclass(frozen=True)
class ProtocolRun:
    outcomes: list[SearchOutcome]
    skipped_probes: list[str]  # no face found in the probe photo
    gallery_faces: int


def run_protocol(
    engine: FaceEngine,
    probes: Sequence[Probe],
    gallery: Sequence[GalleryEntry],
    k_views: int,
    progress: ProgressFn | None = None,
) -> ProtocolRun:
    gallery_ids = {g.identity for g in gallery}
    outcomes, skipped = [], []
    for i, probe in enumerate(probes):
        try:
            template, _ = build_template(
                engine,
                [load_image(p) for p in probe.photos],
                k_views,
                probe.probe_id,
                engine.model_name,
            )
        except (NoFaceError, ValueError):
            skipped.append(probe.probe_id)
            continue
        outcomes.append(outcome_for(probe, rank_tracks(gallery, template.vector), gallery_ids))
        if progress:
            progress(probe.probe_id, (i + 1) / len(probes))
    return ProtocolRun(outcomes, skipped, sum(len(g.index) for g in gallery))


def clean_interocular(gallery: Sequence[GalleryEntry]) -> dict[Path, float]:
    """Median eye distance per clip from a clean gallery (for resolution sweeps)."""
    return {
        g.clip: float(np.median([r.interocular_px for r in g.index.records]))
        if len(g.index)
        else 0.0
        for g in gallery
    }
