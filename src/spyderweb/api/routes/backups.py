"""Encrypted backups (owners only): turn on, back up now, see how they are, delete them."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from spyderweb.api.deps import operator, runtime
from spyderweb.api.runtime import Runtime
from spyderweb.backup.backups import filevault_status
from spyderweb.backup.format import BackupError

router = APIRouter(tags=["backups"])

FILEVAULT_CHECK_S = 300.0  # `fdesetup status` is asked at most every 5 minutes
_filevault: dict = {"at": 0.0, "status": "unknown"}


class TurnOn(BaseModel):
    folder: str
    password: str
    password_again: str


def filevault() -> str:
    if time.monotonic() - _filevault["at"] > FILEVAULT_CHECK_S or not _filevault["at"]:
        _filevault.update(at=time.monotonic(), status=filevault_status())
    return _filevault["status"]


@router.get("/backups")
def backups(rt: Runtime = Depends(runtime)) -> dict:
    return {**rt.backups.status(), "filevault": filevault()}


@router.post("/backups/enable")
def enable(body: TurnOn, rt: Runtime = Depends(runtime), op: str = Depends(operator)) -> dict:
    if body.password != body.password_again:
        raise HTTPException(422, "The two passwords are different. Type the same password twice.")
    try:
        rt.backups.enable(body.folder, body.password, op)
    except BackupError as error:
        raise HTTPException(422, str(error)) from None
    rt.backups.start(op)  # the first backup straight away
    return {**rt.backups.status(), "filevault": filevault()}


@router.post("/backups/run", status_code=202)
def back_up_now(rt: Runtime = Depends(runtime), op: str = Depends(operator)) -> dict:
    try:
        started = rt.backups.start(op)
    except BackupError as error:
        raise HTTPException(409, str(error)) from None
    if not started:
        raise HTTPException(409, "A backup is being made already.")
    return {**rt.backups.status(), "filevault": filevault()}


@router.delete("/backups")
def delete_all(rt: Runtime = Depends(runtime), op: str = Depends(operator)) -> dict:
    deleted = rt.backups.delete_all(op)
    return {**rt.backups.status(), "filevault": filevault(), "deleted": deleted}
