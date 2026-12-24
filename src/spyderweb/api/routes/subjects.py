"""Watchlist subjects, enrolment and reference-photo analysis."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from spyderweb.api.auth import staff_too
from spyderweb.api.deps import (
    PHOTO_TYPES,
    discard_upload,
    face_crop,
    not_found,
    operator,
    runtime,
    save_upload,
)
from spyderweb.api.runtime import (
    MAX_PHOTOS,
    PhotoCheckNeededError,
    PhotoDeleteError,
    PhotoRefusedError,
    Runtime,
)
from spyderweb.enrolment.service import ConsentRequiredError
from spyderweb.enrolment.template import NoFaceError
from spyderweb.storage.db import Subject

router = APIRouter(tags=["subjects"])


def subject_payload(rt: Runtime, subject: Subject) -> dict:
    alerts = rt.db.list_alerts(subject_id=subject.id)
    recent = any(a.status != "rejected" for a in alerts)
    return {
        "id": subject.id,
        "name": subject.name,
        "alias": subject.alias,
        "notes": subject.notes,
        "tags": subject.tags,
        "added_by": subject.created_by,
        "added_at": subject.created_at,
        "consent_by": subject.consent_by,
        "consent_at": subject.consent_at,
        "quality": round(subject.quality, 3),
        "photos": len(subject.photos),
        # Fixed ids (never a position in the list), the main photo first.
        "photo_list": [
            {"id": p.id, "main": p.main, "added_at": p.added_at, "added_by": p.added_by}
            for p in subject.photo_list
        ],
        "main_photo": subject.photo_list[0].id if subject.photo_list else None,
        "max_photos": MAX_PHOTOS,
        "alert_count": len(alerts),
        "last_seen": alerts[0].updated_at if alerts else None,
        "status": "seen" if recent else "watching",
        "armed": subject.id in rt.watchlist.armed_ids,
    }


@router.get("/subjects")
@staff_too
def list_subjects(rt: Runtime = Depends(runtime)) -> list[dict]:
    return [subject_payload(rt, s) for s in rt.db.list_subjects()]


@router.get("/subjects/{subject_id}")
@staff_too
def get_subject(subject_id: str, rt: Runtime = Depends(runtime)) -> dict:
    subject = rt.db.get_subject(subject_id)
    if subject is None:
        raise not_found("Subject")
    history = rt.alert_payloads(rt.db.list_alerts(subject_id=subject_id))
    return {**subject_payload(rt, subject), "history": history}


@router.get("/subjects/{subject_id}/photo")
@staff_too
def subject_photo(subject_id: str, rt: Runtime = Depends(runtime)) -> FileResponse:
    subject = rt.db.get_subject(subject_id)
    if subject is None or not subject.photos:
        raise not_found("Photo")
    # Subject IDs are never reused, but the browser still revalidates (ETag) every time so a
    # photo is never served stale from its cache.
    return FileResponse(subject.photos[0], headers={"Cache-Control": "no-cache"})


@router.get("/subjects/{subject_id}/face.jpg")
@staff_too
def subject_face(subject_id: str, rt: Runtime = Depends(runtime)) -> Response:
    """The main photo cropped around its face; 404 unless it shows exactly one."""
    return face_crop(lambda: rt.subject_face(subject_id))


@router.get("/subjects/{subject_id}/photos/{photo_id}")
@staff_too
def one_photo(subject_id: str, photo_id: int, rt: Runtime = Depends(runtime)) -> FileResponse:
    photo = next((p for p in rt.db.list_photos(subject_id) if p.id == photo_id), None)
    if photo is None or not Path(photo.path).exists():
        raise not_found("Photo")
    return FileResponse(photo.path, headers={"Cache-Control": "no-cache"})


@router.post("/subjects/{subject_id}/photos")
def add_photo(
    subject_id: str,
    photo: UploadFile = File(...),
    confirm: bool = Form(False),
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    """Add a photo (5 at most). 428: the face may be someone else; send again with confirm."""
    subject = rt.db.get_subject(subject_id)
    if subject is None:
        raise not_found("Subject")
    if not subject.consent_by:  # refused before the photo is even stored
        raise HTTPException(409, f"Record consent for {subject.name} before adding photos of them.")
    path = save_upload(photo, PHOTO_TYPES)
    try:
        updated = rt.add_photo(subject_id, path, op, confirmed=confirm)
    except ConsentRequiredError:
        raise HTTPException(
            409, f"Record consent for {subject.name} before adding photos of them."
        ) from None
    except PhotoCheckNeededError as check:
        raise HTTPException(428, str(check)) from None
    except (PhotoRefusedError, NoFaceError, ValueError) as error:
        raise HTTPException(422, str(error)) from error
    finally:
        discard_upload(path)
    return subject_payload(rt, updated)


@router.delete("/subjects/{subject_id}/photos/{photo_id}")
def remove_photo(
    subject_id: str, photo_id: int, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    try:
        updated = rt.remove_photo(subject_id, photo_id, op)
    except KeyError:
        raise not_found("Photo") from None
    except PhotoRefusedError as refused:
        raise HTTPException(422, str(refused)) from None
    except PhotoDeleteError as error:
        raise HTTPException(409, str(error)) from None
    except NoFaceError as error:  # an older photo can't be read any more
        raise HTTPException(422, f"Nothing was changed: {error}") from None
    return subject_payload(rt, updated)


@router.post("/subjects/{subject_id}/photos/{photo_id}/main")
def main_photo(
    subject_id: str, photo_id: int, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    try:
        updated = rt.set_main_photo(subject_id, photo_id, op)
    except KeyError:
        raise not_found("Photo") from None
    return subject_payload(rt, updated)


@router.post("/subjects", status_code=201)
def enrol(
    photo: UploadFile = File(...),
    name: str = Form(...),
    alias: str = Form(""),
    notes: str = Form(""),
    tags: str = Form(""),
    consent: bool = Form(False),
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    if not consent:  # refused before the photo is even stored
        raise HTTPException(422, str(ConsentRequiredError()))
    if not name.strip():
        raise HTTPException(422, "The name can't be empty.")
    path = save_upload(photo, PHOTO_TYPES)
    try:
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        subject = rt.enrol(
            path, name.strip(), op, alias.strip(), notes.strip(), tag_list, consent=consent
        )
    except (NoFaceError, ValueError) as error:
        raise HTTPException(422, str(error)) from error
    finally:
        discard_upload(path)
    return subject_payload(rt, subject)


class SubjectChanges(BaseModel):
    """Only the fields sent are changed. The photo, face data and consent never are."""

    name: str | None = Field(None, max_length=200)
    alias: str | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=5000)
    tags: list[str] | None = None


@router.patch("/subjects/{subject_id}")
def update_subject(
    subject_id: str,
    body: SubjectChanges,
    rt: Runtime = Depends(runtime),
    op: str = Depends(operator),
) -> dict:
    if rt.db.get_subject(subject_id) is None:
        raise not_found("Subject")
    changes: dict[str, object] = {
        k: v.strip() for k, v in body.model_dump(exclude={"tags"}).items() if v is not None
    }
    if body.tags is not None:
        changes["tags"] = [t.strip() for t in body.tags if t.strip()]
    try:
        subject = rt.update_subject(subject_id, op, **changes)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return subject_payload(rt, subject)


@router.post("/subjects/{subject_id}/consent")
def record_consent(
    subject_id: str, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> dict:
    """For people saved before consent was recorded: the signed-in person confirms it now."""
    if rt.db.get_subject(subject_id) is None:
        raise not_found("Subject")
    try:
        subject = rt.record_consent(subject_id, op)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return subject_payload(rt, subject)


@router.delete("/subjects/{subject_id}", status_code=204)
def delete_subject(
    subject_id: str, rt: Runtime = Depends(runtime), op: str = Depends(operator)
) -> None:
    if rt.db.get_subject(subject_id) is None:
        raise not_found("Subject")
    try:
        rt.delete_subject(subject_id, op)
    except PhotoDeleteError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/faces/analyze")
def analyze(photo: UploadFile = File(...), rt: Runtime = Depends(runtime)) -> dict:
    """Detect faces and score photo quality before enrolment (Add Subject, step 2)."""
    path = save_upload(photo, PHOTO_TYPES)
    try:
        return rt.analyze_photo(path)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    finally:
        discard_upload(path)
