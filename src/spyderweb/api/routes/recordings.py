"""Saved recordings and retrospective scans."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from spyderweb.api.auth import staff_too
from spyderweb.api.deps import (
    PHOTO_TYPES,
    VIDEO_TYPES,
    discard_upload,
    not_found,
    operator,
    runtime,
    save_upload,
)
from spyderweb.api.photo_searches import UPLOAD_KEY, SearchNotKeptError
from spyderweb.api.runtime import Runtime
from spyderweb.enrolment.template import NoFaceError
from spyderweb.storage.db import Recording

router = APIRouter(tags=["recordings"])


def recording_payload(r: Recording) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "camera": r.camera,
        "duration_s": round(r.duration_s, 1),
        "added_at": r.added_at,
        "available": Path(r.path).exists(),
    }


@router.get("/recordings")
@staff_too
def list_recordings(rt: Runtime = Depends(runtime)) -> list[dict]:
    return [recording_payload(r) for r in rt.db.list_recordings()]


@router.post("/recordings", status_code=201)
def upload_recording(
    video: UploadFile = File(...),
    name: str = Form(""),
    camera: str = Form(""),
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    folder = rt.data_dir / "recordings"
    path = save_upload(video, VIDEO_TYPES, folder)
    try:
        recording = rt.add_recording(path, name or path.stem, camera)
    except ValueError as error:
        path.unlink(missing_ok=True)
        raise HTTPException(422, str(error)) from error
    rt.db.log(op, "Add recording", "—", f"{recording.id} · {recording.name}")
    return recording_payload(recording)


@router.delete("/recordings/{recording_id}", status_code=204)
def delete_recording(
    recording_id: str, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> None:
    """Forget a recording (stops its replays; deletes the file only if it was uploaded)."""
    if rt.db.get_recording(recording_id) is None:
        raise not_found("Recording")
    rt.delete_recording(recording_id, op)


class RecordingName(BaseModel):
    name: str


@router.patch("/recordings/{recording_id}")
def rename_recording(
    recording_id: str,
    body: RecordingName,
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    """Owners only. Changes the name shown, never the video file."""
    try:
        recording = rt.rename_recording(recording_id, body.name[:1000], op)
    except KeyError:
        raise not_found("Recording") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return recording_payload(recording)


class ScanRequest(BaseModel):
    template_id: str = Field(
        description="Subject ID (SUB-…), quick-scan ID (QS-…) or search photo ID (PS-…)"
    )
    recording_ids: list[str] = Field(min_length=1)


@router.post("/scans", status_code=202)
@staff_too
def start_scan(
    body: ScanRequest,
    request: Request,
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    try:
        job = rt.start_scan(body.template_id, body.recording_ids, op, request.state.session)
    except KeyError as error:
        raise HTTPException(404, f"Unknown subject, quick scan or recording: {error}") from error
    return rt.scan_payload(job)


@router.get("/scans/{scan_id}")
@staff_too
def get_scan(scan_id: str, request: Request, rt: Runtime = Depends(runtime)) -> dict:
    job = rt.scan_for(scan_id, request.state.session)
    if job is None:
        raise not_found("Scan")
    return rt.scan_payload(job)


@router.get("/scans/{scan_id}/candidates/{rank}/face.jpg")
@staff_too
def candidate_face(
    scan_id: str, rank: int, request: Request, rt: Runtime = Depends(runtime)
) -> Response:
    job = rt.scan_for(scan_id, request.state.session)
    if job is None or job.result is None:
        raise not_found("Scan result")
    try:
        return Response(rt.candidate_crop(scan_id, rank), media_type="image/jpeg")
    except (KeyError, StopIteration) as error:
        raise not_found("Candidate") from error


# Searching with a photo ------------------------------------------------------------------
# Only the session that gave the photo can see or use it (anyone else is told it isn't there).


@router.post("/photo-searches", status_code=201)
@staff_too
def start_photo_search(
    request: Request,
    photo: UploadFile = File(...),
    upload_key: str | None = Form(None, pattern=UPLOAD_KEY),
    rt: Runtime = Depends(runtime),
) -> dict:
    """`upload_key` is made by the page: if the page goes before the reply comes, it cancels
    the key (below), and the search is deleted or never kept."""
    path = save_upload(photo, PHOTO_TYPES)
    try:
        return rt.start_photo_search(path, request.state.session, upload_key).payload()
    except SearchNotKeptError as error:
        if error.session_ended:
            raise HTTPException(401, "You have been signed out. Sign in again.") from error
        raise HTTPException(409, "This search was cancelled.") from error
    except NoFaceError as error:
        raise HTTPException(422, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, "This photo can’t be read. Choose a JPEG or PNG photo.") from error
    finally:
        discard_upload(path)  # the search keeps its own copy, deleted with it


class FaceChoice(BaseModel):
    face: int = Field(ge=0)


@router.post("/photo-searches/{search_id}/face")
@staff_too
def choose_search_face(
    search_id: str, body: FaceChoice, request: Request, rt: Runtime = Depends(runtime)
) -> dict:
    try:
        return rt.choose_search_face(search_id, request.state.session, body.face).payload()
    except KeyError as error:
        raise not_found("Search photo") from error
    except IndexError as error:
        raise HTTPException(422, "That face isn’t in the photo.") from error


@router.get("/photo-searches/{search_id}/photo")
@staff_too
def search_photo(search_id: str, request: Request, rt: Runtime = Depends(runtime)) -> Response:
    search = rt.photo_searches.get(search_id, request.state.session)
    if search is None or not search.photo.exists():
        raise not_found("Search photo")
    return FileResponse(search.photo, headers={"Cache-Control": "no-store"})


@router.delete("/photo-searches/uploads/{upload_key}")
@staff_too
def cancel_photo_upload(
    request: Request,
    upload_key: str = PathParam(pattern=UPLOAD_KEY),
    rt: Runtime = Depends(runtime),
) -> dict:
    """The page left while its photo was still uploading: never keep that search."""
    return {"deleted": rt.cancel_photo_upload(request.state.session, upload_key)}


@router.delete("/photo-searches/{search_id}")
@staff_too
def end_photo_search(search_id: str, request: Request, rt: Runtime = Depends(runtime)) -> dict:
    """Delete the photo and its face data. `deleted` is false only if the file couldn't be
    deleted yet (it is tried again every minute)."""
    return {"deleted": rt.end_photo_search(search_id, request.state.session)}
