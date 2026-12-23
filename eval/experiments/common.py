"""Shared setup for experiment scripts E1–E9.

Run any experiment from the project root, e.g.:

    uv run --group eval python eval/experiments/e1_baseline.py --part test

Every result CSV starts with `#` header lines recording the git commit, the
config, the command and the date, so each number in the report is reproducible.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from spyderweb.config import Settings, load_settings  # noqa: E402
from spyderweb.evaluation.degradation import Degradation  # noqa: E402
from spyderweb.evaluation.gallery import (  # noqa: E402
    Split,
    Volunteer,
    load_distractors,
    load_gallery,
    load_split,
)
from spyderweb.evaluation.metrics import SearchOutcome, cmc, fnir, fnir_at_fpir, fpir  # noqa: E402
from spyderweb.evaluation.protocol import (  # noqa: E402
    GalleryEntry,
    ProtocolRun,
    build_gallery,
    probes_for,
    run_protocol,
)
from spyderweb.models import ModelNotFoundError  # noqa: E402
from spyderweb.perception.engine import FaceDetector, FaceEngine  # noqa: E402
from spyderweb.retrieval.threshold import threshold_for  # noqa: E402

ALL_MODELS = ["arcface_r50", "sface", "adaface_ir101"]


@dataclass
class Context:
    args: argparse.Namespace
    settings: Settings
    volunteers: list[Volunteer]
    split: Split
    distractors: list[Path]
    detector: FaceDetector

    def engines(self, settings: Settings | None = None) -> dict[str, FaceEngine]:
        """One engine per requested model, sharing the detector; missing models are skipped."""
        engines = {}
        for name in self.args.models:
            try:
                engines[name] = FaceEngine(settings or self.settings, name, self.detector)
            except ModelNotFoundError as error:
                print(f"skipping {name}: {error}", file=sys.stderr)
        if not engines:
            sys.exit("No requested model is installed. Run: uv run spyderweb models download")
        return engines

    def with_gate(self, gate: float) -> Settings:
        return self.settings.model_copy(
            update={"recognition": replace_model(self.settings.recognition, quality_gate=gate)}
        )


def replace_model(model, **changes):
    return model.model_copy(update=changes)


def parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--config", type=Path, default=None, help="extra YAML config to merge")
    p.add_argument("--models", nargs="+", default=ALL_MODELS, choices=ALL_MODELS)
    p.add_argument("--part", default="test", choices=["validation", "test"])
    p.add_argument("--fpir", type=float, default=0.01, help="target FPIR for FNIR@FPIR")
    return p


def setup(p: argparse.ArgumentParser, needs_split: bool = True) -> Context:
    args = p.parse_args()
    settings = load_settings(args.config)
    paths = settings.paths
    split_path = paths.resolve(paths.split_file)
    if needs_split and not split_path.exists():
        sys.exit("No frozen split. Run: uv run spyderweb split")
    gallery_dir = paths.resolve(paths.gallery_dir)
    volunteers = load_gallery(gallery_dir) if gallery_dir.exists() else []
    split = load_split(split_path) if split_path.exists() else None
    distractors = load_distractors(paths.resolve(paths.distractors_dir))
    return Context(args, settings, volunteers, split, distractors, FaceDetector(settings))


def evaluate(
    ctx: Context,
    engine: FaceEngine,
    settings: Settings | None = None,
    degradation_for: Callable[[Path], Degradation | None] | None = None,
    k_views: int | None = None,
    photos_per_probe: int = 1,
    part: str | None = None,
) -> tuple[ProtocolRun, list[GalleryEntry]]:
    """Index the split's gallery clips (degraded if asked) and run every probe."""
    settings = settings or ctx.settings
    part_name = part or ctx.args.part
    chosen = ctx.split.part(part_name)
    probes = probes_for(ctx.volunteers, ctx.split, part_name, ctx.distractors, photos_per_probe)
    gallery = build_gallery(engine, ctx.volunteers, chosen.gallery, settings, degradation_for)
    k = k_views or settings.recognition.enrolment_views
    return run_protocol(engine, probes, gallery, k), gallery


def summary(outcomes: Sequence[SearchOutcome], target_fpir: float, calibrated_tau: float) -> dict:
    """The standard columns every experiment reports."""
    oracle_fnir, oracle_tau = fnir_at_fpir(outcomes, target_fpir)
    curve = cmc(outcomes, 10)
    return {
        "mated": sum(o.mated for o in outcomes),
        "non_mated": sum(not o.mated for o in outcomes),
        "rank1": round(float(curve[0]), 4),
        "rank5": round(float(curve[4]), 4),
        f"fnir_at_fpir{target_fpir:g}": round(oracle_fnir, 4),
        "tau_at_target": round(oracle_tau, 4),
        "calibrated_tau": round(calibrated_tau, 4),
        "fnir_at_calibrated_tau": round(fnir(outcomes, calibrated_tau), 4),
        "fpir_at_calibrated_tau": round(fpir(outcomes, calibrated_tau), 4),
    }


def calibrated_tau(ctx: Context, model: str) -> float:
    return threshold_for(ctx.settings, model, ctx.args.fpir).value


class Results:
    """Rows written to eval/results/<name>.csv with a reproducibility header."""

    def __init__(self, ctx: Context, name: str):
        self.ctx = ctx
        self.name = name
        self.rows: list[dict] = []
        self.folder = ctx.settings.paths.resolve(ctx.settings.paths.results_dir)

    def add(self, **row) -> None:
        self.rows.append(row)
        print(" · ".join(f"{k}={v}" for k, v in row.items()))

    def save(self) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{self.name}.csv"
        columns = list(dict.fromkeys(k for row in self.rows for k in row))
        with path.open("w", newline="") as f:
            for line in _header(self.ctx):
                f.write(f"# {line}\n")
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(self.rows)
        print(f"\nSaved {path}")
        return path

    def plot(self, x: str, y: str, series: str, title: str, suffix: str = "", **filters) -> Path:
        rows = [r for r in self.rows if all(r.get(k) == v for k, v in filters.items())]
        fig, ax = plt.subplots(figsize=(6, 4))
        for value in dict.fromkeys(r[series] for r in rows):
            points = [(r[x], r[y]) for r in rows if r[series] == value]
            ax.plot([p[0] for p in points], [p[1] for p in points], marker="o", label=str(value))
        ax.set(xlabel=x, ylabel=y, title=title)
        ax.grid(alpha=0.3)
        ax.legend()
        fig.tight_layout()
        path = self.folder / f"{self.name}{suffix}.png"
        self.folder.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=150)
        plt.close(fig)
        return path


def _header(ctx: Context) -> list[str]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    return [
        f"date: {datetime.now().isoformat(timespec='seconds')}",
        f"git_commit: {commit}",
        f"command: {' '.join(sys.argv)}",
        f"config: {ctx.args.config or 'configs/default.yaml'}",
        f"device: {ctx.settings.device} · sample_fps: {ctx.settings.scan.sample_fps}",
        f"part: {getattr(ctx.args, 'part', '')} · target_fpir: {getattr(ctx.args, 'fpir', '')}",
    ]


def clean_degradation(_: Path) -> Degradation | None:
    return None


__all__ = [
    "ALL_MODELS",
    "Context",
    "Degradation",
    "Results",
    "calibrated_tau",
    "clean_degradation",
    "evaluate",
    "parser",
    "replace",
    "setup",
    "summary",
]
