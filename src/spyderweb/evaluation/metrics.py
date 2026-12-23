"""Open-set identification metrics (WORKFLOW §7.4, NIST FRVT conventions).

A *mated* search is for someone present in the searched footage; a *non-mated*
search is for someone absent. Every search returns tracks ranked by score.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class SearchOutcome:
    """One search, reduced to what the metrics need."""

    probe_id: str
    mated: bool
    best_score: float | None  # top-1 score over all tracks (None if footage had no faces)
    true_rank: int | None = None  # 1-based rank of the best track of the true identity
    true_score: float | None = None  # score of that track
    probe_quality: float | None = None  # quality of the matching footage face
    true_yaw_deg: float | None = None  # head yaw of the matching footage face (pose analysis)
    subgroup: dict[str, str] | None = None


def _mated(outcomes: Sequence[SearchOutcome]) -> list[SearchOutcome]:
    return [o for o in outcomes if o.mated]


def _non_mated(outcomes: Sequence[SearchOutcome]) -> list[SearchOutcome]:
    return [o for o in outcomes if not o.mated]


def fpir(outcomes: Sequence[SearchOutcome], threshold: float) -> float:
    """Fraction of non-mated searches that return any candidate at or above the threshold."""
    searches = _non_mated(outcomes)
    if not searches:
        return float("nan")
    hits = sum(o.best_score is not None and o.best_score >= threshold for o in searches)
    return hits / len(searches)


def is_miss(outcome: SearchOutcome, threshold: float, rank: int) -> bool:
    return (
        outcome.true_rank is None
        or outcome.true_score is None
        or outcome.true_rank > rank
        or outcome.true_score < threshold
    )


def fnir(outcomes: Sequence[SearchOutcome], threshold: float, rank: int = 1) -> float:
    """Fraction of mated searches where the true identity is not in the top `rank` at/above τ."""
    searches = _mated(outcomes)
    if not searches:
        return float("nan")
    return sum(is_miss(o, threshold, rank) for o in searches) / len(searches)


def cmc(outcomes: Sequence[SearchOutcome], max_rank: int = 20) -> np.ndarray:
    """CMC[r-1] = fraction of mated searches with the true identity within the top r (no τ)."""
    searches = _mated(outcomes)
    if not searches:
        return np.full(max_rank, np.nan)
    ranks = np.array([o.true_rank if o.true_rank is not None else np.inf for o in searches])
    return np.array([(ranks <= r).mean() for r in range(1, max_rank + 1)])


def threshold_at_fpir(outcomes: Sequence[SearchOutcome], target_fpir: float) -> float:
    """Smallest threshold whose FPIR on these non-mated searches is ≤ target."""
    scores = np.array(
        [o.best_score for o in _non_mated(outcomes) if o.best_score is not None], dtype=float
    )
    if scores.size == 0:
        return -1.0
    return float(np.nextafter(np.quantile(scores, 1 - target_fpir, method="higher"), np.inf))


def fnir_at_fpir(
    outcomes: Sequence[SearchOutcome], target_fpir: float, rank: int = 1
) -> tuple[float, float]:
    """(FNIR, threshold) with the threshold set from these outcomes' non-mated scores."""
    threshold = threshold_at_fpir(outcomes, target_fpir)
    return fnir(outcomes, threshold, rank), threshold


def error_vs_reject(
    outcomes: Sequence[SearchOutcome],
    threshold: float,
    fractions: Sequence[float] = (0.0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5),
    rank: int = 1,
) -> list[tuple[float, float]]:
    """ERC: FNIR after rejecting the lowest-quality fraction of mated searches.

    A useful quality score makes FNIR fall as more low-quality probes are rejected.
    """
    searches = sorted(
        (o for o in _mated(outcomes) if o.probe_quality is not None),
        key=lambda o: o.probe_quality,
    )
    curve = []
    for fraction in fractions:
        kept = searches[int(round(fraction * len(searches))) :]
        error = sum(is_miss(o, threshold, rank) for o in kept) / len(kept) if kept else float("nan")
        curve.append((fraction, error))
    return curve


def by_subgroup(
    outcomes: Sequence[SearchOutcome],
    attribute: str,
    metric: Callable[[Sequence[SearchOutcome]], float],
) -> dict[str, tuple[float, int]]:
    """Metric per subgroup value, with the number of searches in each group."""
    groups: dict[str, list[SearchOutcome]] = {}
    for o in outcomes:
        value = (o.subgroup or {}).get(attribute, "unknown")
        groups.setdefault(value, []).append(o)
    return {value: (metric(group), len(group)) for value, group in sorted(groups.items())}
