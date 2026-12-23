"""Enrolment use-cases shared by the CLI and the API."""

from __future__ import annotations

from pathlib import Path

from spyderweb.config import Settings
from spyderweb.enrolment.template import build_template
from spyderweb.perception.engine import FaceEngine, load_image
from spyderweb.storage.db import Database, Subject, store_reference_photos
from spyderweb.types import Template


class ConsentRequiredError(ValueError):
    """A person can only be added once someone confirms they agreed."""

    def __init__(self) -> None:
        super().__init__(
            "Consent is needed: confirm the person agreed to be added before saving them."
        )


def enrol_subject(
    engine: FaceEngine,
    db: Database,
    settings: Settings,
    photos: list[Path],
    name: str,
    operator: str,
    alias: str = "",
    notes: str = "",
    tags: list[str] | None = None,
    k_views: int | None = None,
    *,
    consent: bool,
) -> tuple[Subject, Template]:
    """Build a template from the photo(s), store subject + photos + template, and log it.

    `consent` must be given explicitly: the person agreed, as confirmed by `operator`, who
    is recorded with the server's clock. Without it ConsentRequiredError is raised and
    nothing is written. Raises NoFaceError / ValueError before anything is written if a
    photo has no face.
    """
    if consent is not True:
        raise ConsentRequiredError()
    k = k_views or settings.recognition.enrolment_views
    subject_id = db.next_subject_id()
    template, quality = build_template(
        engine, [load_image(p) for p in photos], k, subject_id, engine.model_name
    )
    stored = store_reference_photos(
        settings.paths.resolve(settings.paths.data_dir), subject_id, photos
    )
    subject = db.add_subject(
        subject_id, name, operator, quality, stored, alias, notes, tags, consent_by=operator
    )
    db.save_template(template)
    db.log(
        operator,
        "Add subject",
        subject_id,
        f"Enrolled from {len(photos)} photo(s) · K={k} · quality {quality:.0%}",
    )
    return subject, template


def template_for(
    subject: Subject, engine: FaceEngine, db: Database, settings: Settings
) -> Template:
    """The subject's template for the engine's model, built from stored photos if missing."""
    template = db.get_template(subject.id, engine.model_name)
    if template is None:
        images = [load_image(Path(p)) for p in subject.photos]
        template, _ = build_template(
            engine, images, settings.recognition.enrolment_views, subject.id, engine.model_name
        )
        db.save_template(template)
    return template
