"""System status, settings and calibration."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from spyderweb import __version__
from spyderweb.api.auth import staff_too
from spyderweb.api.deps import operator, runtime
from spyderweb.api.runtime import Runtime
from spyderweb.models import RECOGNIZERS
from spyderweb.retrieval.threshold import load_calibrations, threshold_for

router = APIRouter(tags=["system"])


class HealthResponse(BaseModel):
    status: str
    version: str
    device: str
    model: str
    threshold: float | None
    target_fpir: float


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    return HealthResponse(
        status="ok",
        version=__version__,
        device=settings.device,
        model=settings.recognition.model,
        threshold=threshold_for(settings).value,
        target_fpir=settings.matching.target_fpir,
    )


@router.get("/system")
@staff_too
def system(rt: Runtime = Depends(runtime)) -> dict:
    models_dir = rt.settings.paths.resolve(rt.settings.paths.models_dir)
    return {
        **rt.settings_payload(),
        "version": __version__,
        "models_installed": {
            name: file.path(models_dir).exists() for name, file in RECOGNIZERS.items()
        },
        "subjects": len(rt.db.list_subjects()),
        "armed": len(rt.watchlist),
        "sources_online": sum(s.status == "online" for s in rt.sources.values()),
        "sources_total": len(rt.sources),
    }


class SettingsUpdate(BaseModel):
    model: Literal["arcface_r50", "sface", "adaface_ir101"] | None = None
    target_fpir: float | None = Field(None, gt=0, lt=1)
    quality_gate: float | None = Field(None, ge=0, le=1)
    confirmed_days: Literal[1, 7, 30] | None = None  # how long "It's them" pictures stay


@router.put("/settings")
def update_settings(
    body: SettingsUpdate, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    rt.update_settings(body.model, body.target_fpir, body.quality_gate, body.confirmed_days)
    rt.db.log(
        op,
        "Settings",
        "—",
        ", ".join(f"{k}={v}" for k, v in body.model_dump().items() if v is not None),
    )
    return rt.settings_payload()


@router.get("/calibration")
def calibration(rt: Runtime = Depends(runtime)) -> dict:
    """Thresholds for the current model at each calibrated FPIR, and the stranger-score sample."""
    settings = rt.settings
    path = settings.paths.resolve(settings.paths.calibration_file)
    model, gate = settings.recognition.model, settings.recognition.quality_gate
    entries = [
        c for c in load_calibrations(path).values() if c.model == model and c.quality_gate == gate
    ]
    current = threshold_for(settings)
    return {
        "model": model,
        "quality_gate": gate,
        "current": {"threshold": current.value, "source": current.source},
        "provisional_threshold": settings.matching.provisional_thresholds.get(model),
        "calibrations": [
            {
                "target_fpir": c.target_fpir,
                "threshold": c.threshold,
                "non_mated_searches": c.non_mated_searches,
                "reliable": c.reliable,
                "calibrated_at": c.calibrated_at,
            }
            for c in sorted(entries, key=lambda c: c.target_fpir)
        ],
        "non_mated_scores": next((c.scores_sample for c in entries if c.scores_sample), []),
    }
