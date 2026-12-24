"""Shared request helpers for route modules."""

from __future__ import annotations

import logging
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException, Request, Response, UploadFile

from spyderweb.accounts import Account
from spyderweb.api.runtime import Runtime

logger = logging.getLogger(__name__)

PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_TYPES = {".mp4", ".mov", ".avi", ".mkv"}


def runtime(request: Request) -> Runtime:
    return request.app.state.runtime


def account(request: Request) -> Account:
    """The signed-in account (the server checked the session before the route runs)."""
    return request.state.account


def operator(request: Request) -> str:
    """Every action is logged under the name of the signed-in account, taken from the
    session (never from anything the browser says)."""
    return request.state.account.name


def save_upload(upload: UploadFile, allowed: set[str], folder: Path | None = None) -> Path:
    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(415, f"Unsupported file type {suffix or '(none)'}")
    folder = folder or Path(tempfile.mkdtemp(prefix="spyder-upload-"))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{Path(upload.filename).stem[:60]}{suffix}"
    with target.open("wb") as out:
        shutil.copyfileobj(upload.file, out)
    return target


def discard_upload(path: Path) -> None:
    """Delete a temporary upload and its private temp folder."""
    if path.parent.name.startswith("spyder-upload-"):
        shutil.rmtree(path.parent, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def not_found(what: str) -> HTTPException:
    return HTTPException(404, f"{what} not found")


def face_crop(make: Callable[[], bytes | None]) -> Response:
    """A saved photo cropped around its face. 404 when there is none (the page then shows the
    whole photo). The browser is told not to store it."""
    try:
        crop = make()
    except KeyError:
        raise not_found("Photo") from None
    except Exception as error:  # noqa: BLE001 — nothing is remembered: the next request tries again
        logger.warning("Could not crop a saved photo: %s", type(error).__name__)
        raise HTTPException(503, "The face couldn't be cropped now. Try again.") from error
    headers = {"Cache-Control": "no-store"}
    if crop is None:
        raise HTTPException(404, "This photo doesn't show exactly one clear face.", headers)
    return Response(crop, media_type="image/jpeg", headers=headers)
