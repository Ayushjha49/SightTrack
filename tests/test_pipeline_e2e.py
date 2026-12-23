"""End-to-end: enrol from one photo, then scan two videos through the real CLI.

Uses InsightFace's bundled public sample images turned into short, degraded
videos. Skipped when the models have not been downloaded (e.g. in CI).
"""

from pathlib import Path

import cv2
import insightface
import numpy as np
import pytest
from typer.testing import CliRunner

from spyderweb.cli import app, live_app
from spyderweb.config import PROJECT_ROOT, load_settings
from spyderweb.models import DETECTOR, RECOGNIZERS

MODELS_DIR = PROJECT_ROOT / "models"
SAMPLES = Path(insightface.__file__).parent / "data" / "images"

pytestmark = pytest.mark.skipif(
    not all(f.path(MODELS_DIR).exists() for f in (DETECTOR, RECOGNIZERS["arcface_r50"])),
    reason="face models not downloaded (run: uv run spyderweb models download)",
)

runner = CliRunner()


def make_video(image: np.ndarray, path: Path, scale: float, seconds: float = 2.0) -> Path:
    """Write a short clip of the image, downscaled and JPEG-compressed, drifting sideways."""
    small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    _, encoded = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 40])
    degraded = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    h, w = degraded.shape[:2]
    fps = 25
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    for i in range(int(seconds * fps)):
        shift = np.float32([[1, 0, i % 10], [0, 1, 0]])
        writer.write(cv2.warpAffine(degraded, shift, (w, h), borderMode=cv2.BORDER_REFLECT))
    writer.release()
    return path


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "test.yaml"
    path.write_text(
        "paths:\n"
        f"  data_dir: {tmp_path / 'data'}\n"
        f"  models_dir: {MODELS_DIR}\n"
        f"  database: {tmp_path / 'data' / 'spyder.db'}\n"
        f"  index_cache_dir: {tmp_path / 'cache'}\n"
    )
    return path


def run(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


def split_group_photo(tmp_path: Path) -> tuple[Path, np.ndarray, np.ndarray]:
    """From the 6-person sample: a cropped reference of one person, the full group,
    and the group with that person blacked out (5 strangers remain)."""
    from spyderweb.perception.engine import FaceEngine

    group = cv2.imread(str(SAMPLES / "t1.jpg"))
    face = FaceEngine(load_settings()).largest_face(group)
    assert face is not None
    x1, y1, x2, y2 = face.bbox
    mx, my = (x2 - x1) // 2, (y2 - y1) // 2
    crop = group[max(0, y1 - my) : y2 + my, max(0, x1 - mx) : x2 + mx]
    reference = tmp_path / "reference.jpg"
    cv2.imwrite(str(reference), cv2.resize(crop, None, fx=2, fy=2))

    without = group.copy()
    without[max(0, y1 - my) : y2 + my, max(0, x1 - mx) : x2 + mx] = 0
    return reference, group, without


def faces_checked(output: str) -> int:
    return int(output.split(" faces checked")[0].split()[-1])


def test_enrol_then_find_in_one_video_and_not_the_other(tmp_path: Path, config: Path):
    reference, group, without = split_group_photo(tmp_path)
    with_subject = make_video(group, tmp_path / "with_subject.mp4", scale=0.5)
    without_subject = make_video(without, tmp_path / "without_subject.mp4", scale=0.5)

    out = run("enrol", str(reference), "--name", "Sample A", "--consent", "--config", str(config))
    assert "SUB-0001" in out

    found = run("scan", str(with_subject), "--subject", "SUB-0001", "--config", str(config))
    assert "1 CANDIDATE SIGHTING" in found

    absent = run("scan", str(without_subject), "--subject", "SUB-0001", "--config", str(config))
    assert "NO MATCH FOUND" in absent
    assert faces_checked(absent) > 0  # strangers were searched, not an empty video

    log = run("log", "--config", str(config))
    assert "Add subject" in log and "Search" in log


def test_live_watch_raises_one_alert_and_stores_only_its_evidence(tmp_path: Path, config: Path):
    reference, group, without = split_group_photo(tmp_path)
    clip = make_video(group, tmp_path / "replay.mp4", scale=0.5, seconds=3.0)
    run("enrol", str(reference), "--name", "Sample A", "--consent", "--config", str(config))

    result = runner.invoke(live_app, ["--source", str(clip), "--fast", "--config", str(config)])

    assert result.exit_code == 0, result.output
    assert result.output.count("CANDIDATE MATCH") == 1
    assert "1 alert(s) raised" in result.output
    evidence = tmp_path / "data" / "evidence"
    assert [p.name for p in evidence.iterdir()] == ["ALT-0001"]
