"""Match threshold: calibrated from data when available, provisional otherwise (WORKFLOW §7.3).

Calibration: run searches for people who are NOT in the footage (non-mated),
take each search's best track score (the score that would cause a false alarm),
and set the threshold at the (1 - target FPIR) quantile of those scores.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from spyderweb.config import Settings


@dataclass(frozen=True)
class Calibration:
    model: str
    target_fpir: float
    quality_gate: float
    threshold: float
    non_mated_searches: int
    reliable: bool  # enough searches to estimate this FPIR
    calibrated_at: str
    # Evenly spaced quantiles of the non-mated scores, for the UI's "how strangers score" chart.
    scores_sample: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class ThresholdInfo:
    value: float
    source: str  # "calibrated" | "provisional"
    calibration: Calibration | None = None


def min_searches_for(target_fpir: float) -> int:
    """Rule of thumb: about 10 expected false alarms needed, so ≥ 10 / FPIR searches."""
    return math.ceil(10 / target_fpir)


def calibrate(
    non_mated_best_scores: list[float] | np.ndarray,
    target_fpir: float,
    model: str,
    quality_gate: float,
) -> Calibration:
    """Threshold so that at most `target_fpir` of non-mated searches return a candidate."""
    scores = np.asarray(non_mated_best_scores, dtype=np.float64)
    if scores.size == 0:
        raise ValueError("Calibration needs at least one non-mated search")
    # Smallest threshold with FPIR ≤ target; candidates are returned at score >= threshold.
    quantile = float(np.quantile(scores, 1 - target_fpir, method="higher"))
    threshold = float(np.nextafter(quantile, np.inf))
    return Calibration(
        model=model,
        target_fpir=target_fpir,
        quality_gate=quality_gate,
        threshold=threshold,
        non_mated_searches=int(scores.size),
        reliable=scores.size >= min_searches_for(target_fpir),
        calibrated_at=datetime.now().isoformat(timespec="seconds"),
        scores_sample=[round(float(v), 4) for v in np.quantile(scores, np.linspace(0, 1, 501))],
    )


def _key(c: Calibration | tuple[str, float, float]) -> str:
    model, fpir, gate = (
        (c.model, c.target_fpir, c.quality_gate) if isinstance(c, Calibration) else c
    )
    return f"{model}|fpir={fpir:g}|gate={gate:g}"


def load_calibrations(path: Path) -> dict[str, Calibration]:
    if not path.exists():
        return {}
    return {k: Calibration(**v) for k, v in json.loads(path.read_text()).items()}


def save_calibration(path: Path, calibration: Calibration) -> None:
    entries = load_calibrations(path)
    entries[_key(calibration)] = calibration
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: asdict(v) for k, v in sorted(entries.items())}, indent=2))


def threshold_for(
    settings: Settings, model: str | None = None, target_fpir: float | None = None
) -> ThresholdInfo:
    model = model or settings.recognition.model
    fpir = settings.matching.target_fpir if target_fpir is None else target_fpir
    gate = settings.recognition.quality_gate
    path = settings.paths.resolve(settings.paths.calibration_file)
    calibration = load_calibrations(path).get(_key((model, fpir, gate)))
    # An unreliable calibration (too few non-mated searches) is never used for matching.
    if calibration and calibration.reliable:
        return ThresholdInfo(calibration.threshold, "calibrated", calibration)
    return ThresholdInfo(settings.matching.provisional_thresholds.get(model, 0.36), "provisional")
