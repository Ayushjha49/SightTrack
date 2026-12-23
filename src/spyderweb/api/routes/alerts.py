"""Candidate-match alerts, their evidence, operator decisions, and the activity log."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from spyderweb.api.auth import staff_too
from spyderweb.api.deps import not_found, operator, runtime
from spyderweb.api.runtime import AnswerRefusedError, Runtime

router = APIRouter(tags=["alerts"])


@router.get("/alerts")
@staff_too
def list_alerts(rt: Runtime = Depends(runtime)) -> list[dict]:
    return rt.alert_payloads(rt.db.list_alerts())


@router.get("/alerts/{alert_id}")
@staff_too
def get_alert(alert_id: str, rt: Runtime = Depends(runtime)) -> dict:
    alert = rt.db.get_alert(alert_id)
    if alert is None:
        raise not_found("Alert")
    return rt.alert_payload(alert)


@router.get("/alerts/{alert_id}/{image}.jpg")
@staff_too
def evidence(
    alert_id: str, image: Literal["face", "frame"], rt: Runtime = Depends(runtime)
) -> FileResponse:
    alert = rt.db.get_alert(alert_id)
    path = Path(alert.evidence_dir) / f"{image}.jpg" if alert else None
    if path is None or not path.exists():
        raise not_found("Evidence")
    return FileResponse(path, media_type="image/jpeg")


class Decision(BaseModel):
    status: Literal["confirmed", "rejected", "escalated"]
    note: str = ""
    revision: int  # the version of the sighting the person answered


class Undo(BaseModel):
    revision: int  # the answer the person was looking at; a newer one is never undone


@router.post("/alerts/{alert_id}/decision")
@staff_too
def decide(
    alert_id: str, body: Decision, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    try:
        alert = rt.decide_alert(alert_id, body.status, body.note, op, body.revision)
    except KeyError:
        raise not_found("Alert") from None
    except AnswerRefusedError as refused:
        raise HTTPException(409, str(refused)) from None
    return rt.alert_payload(alert)


@router.post("/alerts/{alert_id}/undo")
@staff_too
def undo(
    alert_id: str, body: Undo, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    """Put an answered sighting back in To check ("Undo" and "Change answer")."""
    try:
        alert = rt.undo_answer(alert_id, op, body.revision)
    except KeyError:
        raise not_found("Alert") from None
    except AnswerRefusedError as refused:
        raise HTTPException(409, str(refused)) from None
    return rt.alert_payload(alert)


class DiscardRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)


@router.post("/alerts/discard")
def discard(
    body: DiscardRequest, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    """Owners only: delete sightings for good, pictures first. Says which worked."""
    return rt.discard_alerts(body.ids, op)


@router.post("/alerts/{alert_id}/report", status_code=204)
@staff_too
def report_opened(
    alert_id: str, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> None:
    """The printable report of a sighting was opened (to print or save as PDF): log it."""
    alert = rt.db.get_alert(alert_id)
    if alert is None:
        raise not_found("Alert")
    rt.db.log(op, "Report", alert.subject_id, f"{alert_id} report opened")


@router.get("/audit")
def audit(rt: Runtime = Depends(runtime)) -> list[dict]:
    """Read-only activity log, newest first."""
    return [vars(e) for e in rt.db.audit_log()]
