"""Typed application settings loaded from YAML.

Every tunable value (thresholds, paths, fps, model choice) lives in configs/*.yaml,
never as a constant in code.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = PROJECT_ROOT / "configs" / "default.yaml"
LOCAL_CONFIG = PROJECT_ROOT / "configs" / "local.yaml"
CONFIG_ENV = "SPYDER_CONFIG"  # extra config file, e.g. set by `spyderweb serve --config`

Device = Literal["auto", "cpu", "mps", "cuda"]
ModelName = Literal["arcface_r50", "sface", "adaface_ir101"]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PathsConfig(_Section):
    """Paths are relative to the project root unless absolute."""

    data_dir: Path = Path("data")
    models_dir: Path = Path("models")
    database: Path = Path("data/spyder.db")
    index_cache_dir: Path = Path("data/cache/indexes")
    calibration_file: Path = Path("data/calibration.json")
    gallery_dir: Path = Path("data/gallery")
    distractors_dir: Path = Path("data/distractors")
    tinyface_dir: Path = Path("data/benchmarks/tinyface")
    split_file: Path = Path("eval/protocols/split.json")
    results_dir: Path = Path("eval/results")

    def resolve(self, path: Path) -> Path:
        return path if path.is_absolute() else PROJECT_ROOT / path


class RecognitionConfig(_Section):
    model: ModelName = "arcface_r50"
    det_size: int = Field(640, ge=128)
    det_threshold: float = Field(0.5, gt=0.0, lt=1.0)
    quality_gate: float = Field(0.0, ge=0.0, le=1.0)
    enrolment_views: int = Field(1, ge=1)


class MatchingConfig(_Section):
    target_fpir: float = Field(0.01, gt=0.0, lt=1.0)
    # Used only until `spyderweb calibrate` has produced a threshold for the model.
    provisional_thresholds: dict[str, float] = {
        "arcface_r50": 0.36,
        "sface": 0.36,
        "adaface_ir101": 0.36,
    }
    top_r: int = Field(20, ge=1)


class ScanConfig(_Section):
    sample_fps: float = Field(5, gt=0)
    track_iou: float = Field(0.3, gt=0.0, lt=1.0)
    track_max_gap_s: float = Field(1.0, gt=0)


class LiveConfig(_Section):
    sample_fps: float = Field(5, gt=0)  # frames per second run through face recognition
    display_fps: float = Field(25, gt=0)  # frames per second shown on the camera wall
    alert_cooldown_s: float = Field(60, ge=0)
    stall_timeout_s: float = Field(5, gt=0)  # no new picture for this long: camera offline


class StorageConfig(_Section):
    # How long a sighting's pictures are kept. "It's them": from the answer (the Settings page
    # offers 1, 7 or 30 days). "Someone else": from the answer. Never answered: from the
    # sighting, and only once the app has said so for `deletion_warning_days`.
    evidence_retention_days: int = Field(7, ge=0)
    rejected_retention_days: int = Field(1, ge=0)
    unanswered_retention_days: int = Field(30, ge=1)
    deletion_warning_days: int = Field(3, ge=0)
    index_cache_max_gb: float = Field(2.0, gt=0)
    index_cache_max_age_days: int = Field(7, ge=0)
    cleanup_interval_hours: float = Field(24, gt=0)
    # Copies of the database taken before an upgrade hold personal data too.
    upgrade_copy_retention_days: int = Field(30, ge=0)


class ApiConfig(_Section):
    host: str = "127.0.0.1"
    port: int = Field(8000, ge=1, le=65535)
    cors_origins: list[str] = ["http://localhost:5173"]


class Settings(_Section):
    device: Device = "auto"
    paths: PathsConfig = PathsConfig()
    recognition: RecognitionConfig = RecognitionConfig()
    matching: MatchingConfig = MatchingConfig()
    scan: ScanConfig = ScanConfig()
    live: LiveConfig = LiveConfig()
    storage: StorageConfig = StorageConfig()
    api: ApiConfig = ApiConfig()


def _deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: Path) -> dict:
    with path.open() as f:
        return yaml.safe_load(f) or {}


def load_settings(config_path: Path | None = None) -> Settings:
    """Load settings: default config, then local overrides, then an explicit file, then the
    choices saved from the Settings page.

    Without an explicit file, $SPYDER_CONFIG is used if set (so the API server
    process started by `spyderweb serve --config` sees the same settings).
    """
    if config_path is None and os.environ.get(CONFIG_ENV):
        config_path = Path(os.environ[CONFIG_ENV])
    data = _read_yaml(DEFAULT_CONFIG)
    for override in (LOCAL_CONFIG, config_path):
        if override is not None and override.exists():
            data = _deep_merge(data, _read_yaml(override))
    from spyderweb.storage.saved_settings import with_saved_choices  # it needs Settings

    return with_saved_choices(Settings.model_validate(data))  # and the Settings page's choices
