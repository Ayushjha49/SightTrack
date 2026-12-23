"""Changes made on the Settings page, saved in the data folder so they last.

Only the choices the Settings page offers are kept: the matching engine, how careful
matching is, the minimum face quality, and how long pictures of "It's them" sightings stay.
They are read at start-up on top of the config files. The file is written next to itself and
swapped in, so a crash never leaves half a file, and it is private (0600) from the moment it
is created. Backups include it.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from spyderweb.config import Settings

FILE_NAME = "settings.json"
log = logging.getLogger(__name__)


class SavedChoices(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = None
    target_fpir: float | None = Field(None, gt=0, lt=1)
    quality_gate: float | None = Field(None, ge=0, le=1)
    confirmed_days: int | None = Field(None, ge=0)


def saved_settings_path(settings: Settings) -> Path:
    return settings.paths.resolve(settings.paths.data_dir) / FILE_NAME


def read_choices(path: Path) -> SavedChoices | None:
    try:
        return SavedChoices.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValidationError, ValueError):
        log.warning(
            "The saved settings in %s can't be read, so the configured ones are used.", path
        )
        return None


def with_saved_choices(settings: Settings) -> Settings:
    """`settings` with the Settings-page choices saved in its data folder, if any."""
    choices = read_choices(saved_settings_path(settings))
    if choices is None:
        return settings
    recognition = settings.recognition.model_copy(
        update={
            k: v
            for k, v in (("model", choices.model), ("quality_gate", choices.quality_gate))
            if v is not None
        }
    )
    matching = settings.matching
    if choices.target_fpir is not None:
        matching = matching.model_copy(update={"target_fpir": choices.target_fpir})
    storage = settings.storage
    if choices.confirmed_days is not None:
        storage = storage.model_copy(update={"evidence_retention_days": choices.confirmed_days})
    try:
        return Settings.model_validate(
            {
                **settings.model_dump(),
                "recognition": recognition.model_dump(),
                "matching": matching.model_dump(),
                "storage": storage.model_dump(),
            }
        )
    except ValidationError:
        log.warning("The saved settings don't fit this version, so the configured ones are used.")
        return settings


def save_choices(settings: Settings) -> None:
    """Save the current Settings-page choices."""
    path = saved_settings_path(settings)
    choices = {
        "model": settings.recognition.model,
        "target_fpir": settings.matching.target_fpir,
        "quality_gate": settings.recognition.quality_gate,
        "confirmed_days": settings.storage.evidence_retention_days,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{FILE_NAME}.{os.getpid()}.tmp")
    temp.unlink(missing_ok=True)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(choices, file, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
