"""Live sources (camera wall), MJPEG video, and quick scan."""

from __future__ import annotations

import asyncio
import time
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from spyderweb.accounts import Account
from spyderweb.api.auth import SESSION_CHECK_S, session_account, staff_too
from spyderweb.api.deps import (
    PHOTO_TYPES,
    account,
    discard_upload,
    face_crop,
    not_found,
    operator,
    runtime,
    save_upload,
)
from spyderweb.api.runtime import PhotoDeleteError, QuickScan, Runtime
from spyderweb.enrolment.template import NoFaceError
from spyderweb.sources.live import without_login

router = APIRouter(tags=["live"])
STREAM_INTERVAL_S = 0.04  # up to 25 fps to the browser (only new frames are sent)
BOUNDARY = "frame"
NAME_MAX = 60


class SourceRequest(BaseModel):
    kind: Literal["replay", "live", "network"]
    target: str  # recording id (replay), camera index or "mac" (live), URL (network)
    name: str = ""


@router.get("/cameras")
def cameras() -> list[dict]:
    """Local cameras by name, with the built-in one marked (virtual cameras flagged)."""
    from spyderweb.sources.devices import built_in_camera_index, list_cameras

    devices = list_cameras()
    built_in = built_in_camera_index(devices)
    return [
        {"index": d.index, "name": d.name, "virtual": d.is_virtual, "built_in": d.index == built_in}
        for d in devices
    ]


@router.get("/sources")
@staff_too
def list_sources(rt: Runtime = Depends(runtime)) -> list[dict]:
    return [rt.source_payload(s) for s in rt.sources.values()]


@router.post("/sources", status_code=201)
def add_source(
    body: SourceRequest, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    spec, device_name = body.target, None
    if body.kind == "replay":
        recording = rt.db.get_recording(body.target)
        if recording is None:
            raise not_found("Recording")
        spec = recording.path
        name = body.name or recording.name
    elif body.kind == "live":
        spec, device_name = computer_camera(body.target)
        name = body.name or device_name or "This computer’s camera"
    else:
        name = body.name or without_login(body.target)
    state = rt.add_source(body.kind, spec, name.strip()[:NAME_MAX], op, device_name)
    rt.db.log(op, "Add source", "—", f"{state.id} · {state.name}")
    return rt.source_payload(state)


def computer_camera(target: str) -> tuple[str, str | None]:
    """The camera's number and its name, so a restart can tell if another camera took the
    number. Only lists the cameras; none is switched on."""
    from spyderweb.sources.devices import built_in_camera_index, list_cameras

    devices = list_cameras()
    if target == "mac":
        target = str(built_in_camera_index(devices))
    if not target.isdigit():
        raise HTTPException(422, "Choose one of this computer's cameras.")
    found = next((d for d in devices if d.index == int(target)), None)
    return target, found.name if found else None


class RenameRequest(BaseModel):
    name: str


@router.patch("/sources/{source_id}")
def rename_source(
    source_id: str, body: RenameRequest, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    if source_id not in rt.sources:
        raise not_found("Source")
    old = rt.sources[source_id].name
    try:
        state = rt.rename_source(source_id, body.name[:NAME_MAX])
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if state.name != old:
        rt.db.log(op, "Rename source", "—", f"{state.id} · {old} → {state.name}")
    return rt.source_payload(state)


class AlertHoursRequest(BaseModel):
    hours: dict | None = None  # None: always; else {"days": [0-6], "start": "HH:MM", "end": …}


@router.put("/sources/{source_id}/alert-hours")
def set_alert_hours(
    source_id: str,
    body: AlertHoursRequest,
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    if source_id not in rt.sources:
        raise not_found("Source")
    old = rt.sources[source_id].alert_hours
    try:
        state, changed = rt.set_alert_hours(source_id, body.hours)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if changed:
        before = old.words() if old else "always"
        after = state.alert_hours.words() if state.alert_hours else "always"
        rt.db.log(op, "Alert hours", "—", f"{state.id} · {before} → {after}")
    return rt.source_payload(state)


class KeepWatchingRequest(BaseModel):
    keep_watching: bool


@router.put("/sources/{source_id}/keep-watching")
def set_keep_watching(
    source_id: str,
    body: KeepWatchingRequest,
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    """ "Keep watching when SightTrack is closed" (owners only, like every unmarked route)."""
    if source_id not in rt.sources:
        raise not_found("Source")
    try:
        state, changed = rt.set_keep_watching(source_id, body.keep_watching)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if changed:
        words = "on" if state.keep_watching else "off"
        rt.db.log(op, "Keep watching when closed", "—", f"{state.id} · {state.name} · {words}")
    return rt.source_payload(state)


@router.delete("/sources/{source_id}", status_code=204)
def remove_source(
    source_id: str, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> None:
    if source_id not in rt.sources:
        raise not_found("Source")
    rt.remove_source(source_id, forget=True)  # the only place a saved camera is deleted
    rt.db.log(op, "Remove source", "—", source_id)


@router.post("/sources/{source_id}/stop")
def stop_source(
    source_id: str, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    """Turn a camera off (it stays off until an owner turns it on) or stop a recorded
    video (it offers "Play again")."""
    if source_id not in rt.sources:
        raise not_found("Source")
    state = rt.stop_source(source_id)
    action = "Stop source" if state.kind == "replay" else "Turn camera off"
    rt.db.log(op, action, "—", f"{state.id} · {state.name}")
    return rt.source_payload(state)


class OrientationRequest(BaseModel):
    mirror: bool = False
    rotate180: bool = False


@router.post("/sources/{source_id}/orientation")
def orient(source_id: str, body: OrientationRequest, rt: Runtime = Depends(runtime)) -> dict:
    """Flip a feed left-right and/or rotate it 180° (for mirrored or upside-down cameras)."""
    if source_id not in rt.sources:
        raise not_found("Source")
    return rt.source_payload(rt.orient_source(source_id, body.mirror, body.rotate180))


@router.post("/sources/{source_id}/reconnect")
@staff_too  # staff may try a dropped camera again; turning on one that is off is the owner's
def reconnect(
    source_id: str, rt: Runtime = Depends(runtime), me: Account = Depends(account)
) -> dict:
    """ "Turn on" for a camera that is off, "Reconnect" for one that dropped, "Play again"
    for a recorded video. Nothing else starts a camera that is off."""
    if source_id not in rt.sources:
        raise not_found("Source")
    old = rt.sources[source_id]
    was_off = bool(old.off) and old.kind != "replay"
    if old.off and me.role != "owner":
        raise HTTPException(
            403,
            "This camera is off. Only an owner can turn it on."
            if was_off
            else "An owner stopped this video, so only an owner can play it again.",
        )
    state = rt.reconnect_source(source_id)
    if was_off:
        rt.db.log(me.name, "Turn camera on", "—", f"{state.id} · {state.name}")
    return rt.source_payload(state)


@router.get("/sources/{source_id}/snapshot.jpg")
@staff_too
def snapshot(source_id: str, rt: Runtime = Depends(runtime)) -> Response:
    state = rt.sources.get(source_id)
    if state is None or not state.latest_jpeg:
        raise not_found("Frame")
    return Response(state.latest_jpeg, media_type="image/jpeg")


@router.get("/sources/{source_id}/stream")
@staff_too
async def stream(
    source_id: str, request: Request, rt: Runtime = Depends(runtime)
) -> StreamingResponse:
    """MJPEG stream of the annotated live view (works directly in an <img> tag).

    Ends when the viewer leaves or the source stops, so idle streams never pile up and
    use up the browser's few connections to the server.
    """
    if source_id not in rt.sources:
        raise not_found("Source")

    def latest_frame() -> bytes | None:
        """The newest JPEG while the source plays; None once it stops or is removed."""
        state = rt.sources.get(source_id)
        return state.latest_jpeg if state and state.status in ("connecting", "online") else None

    session = request.state.session
    checked = time.monotonic()

    async def frames():
        nonlocal checked
        last = b""
        while not rt.closing.is_set() and not await request.is_disconnected():
            if time.monotonic() - checked >= SESSION_CHECK_S:  # signed out: the video ends
                if await asyncio.to_thread(session_account, request.app, session) is None:
                    return
                checked = time.monotonic()
            jpeg = latest_frame()
            if jpeg is None:
                return
            if jpeg and jpeg is not last:
                last = jpeg
                yield (
                    (
                        f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                        f"Content-Length: {len(jpeg)}\r\n\r\n"
                    ).encode()
                    + jpeg
                    + b"\r\n"
                )
            await asyncio.sleep(STREAM_INTERVAL_S)

    return StreamingResponse(frames(), media_type=f"multipart/x-mixed-replace; boundary={BOUNDARY}")


# Quick scan --------------------------------------------------------------------------


def quick_payload(q: QuickScan) -> dict:
    return {
        "id": q.id,
        "quality": round(q.quality, 3),
        "armed_at": q.armed_at,
        "operator": q.operator,
    }


@router.get("/quickscans")
@staff_too
def list_quick_scans(rt: Runtime = Depends(runtime)) -> list[dict]:
    return [quick_payload(q) for q in rt.quick_scans.values()]


@router.post("/quickscans", status_code=201)
@staff_too
def quick_scan(
    photo: UploadFile = File(...), rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    path = save_upload(photo, PHOTO_TYPES)
    try:
        return quick_payload(rt.quick_scan(path, op))
    except (NoFaceError, ValueError) as error:
        raise HTTPException(422, str(error)) from error
    finally:
        discard_upload(path)


@router.get("/quickscans/{qs_id}/photo")
@staff_too
def quick_scan_photo(qs_id: str, rt: Runtime = Depends(runtime)) -> FileResponse:
    quick = rt.quick_scans.get(qs_id)
    if quick is None:
        raise not_found("Quick scan")
    return FileResponse(quick.photo)


@router.get("/quickscans/{qs_id}/face.jpg")
@staff_too
def quick_scan_face(qs_id: str, rt: Runtime = Depends(runtime)) -> Response:
    """The quick look photo cropped around its face; 404 unless it shows exactly one."""
    return face_crop(lambda: rt.quick_scan_face(qs_id))


@router.delete("/quickscans/{qs_id}", status_code=204)
@staff_too
def discard(qs_id: str, rt: Runtime = Depends(runtime), op: str = Depends(operator)) -> None:
    if qs_id not in rt.quick_scans:
        raise not_found("Quick scan")
    try:
        rt.discard_quick_scan(qs_id, op)
    except PhotoDeleteError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/quickscans/{qs_id}/save", status_code=201)
def save_as_subject(
    qs_id: str,
    name: str = Form(...),
    alias: str = Form(""),
    notes: str = Form(""),
    tags: str = Form(""),
    consent: bool = Form(False),
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    from spyderweb.api.routes.subjects import subject_payload
    from spyderweb.enrolment.service import ConsentRequiredError

    if qs_id not in rt.quick_scans:
        raise not_found("Quick scan")
    if not consent:
        raise HTTPException(422, str(ConsentRequiredError()))
    if not name.strip():
        raise HTTPException(422, "The name can't be empty.")
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    try:
        subject, problem = rt.save_quick_scan(
            qs_id, name.strip(), op, alias.strip(), notes.strip(), tag_list, consent=consent
        )
    except (NoFaceError, ValueError) as error:
        raise HTTPException(422, str(error)) from error
    # The person is saved either way; `quick_look_problem` says the quick look goes on.
    return {**subject_payload(rt, subject), "quick_look_problem": problem}
