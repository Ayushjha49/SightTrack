"""Pretrained model registry: where each model comes from and how to verify it.

All three recognizers share one detector (SCRFD-10G from InsightFace buffalo_l)
and the same 5-point 112x112 alignment, so comparisons isolate the embedding model.

Licences: InsightFace weights are non-commercial research only; SFace (OpenCV
Zoo) is Apache-2.0; AdaFace weights are MIT.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

BUFFALO_L_ZIP = (
    "https://github.com/deepinsight/insightface/releases/download/model-zoo/buffalo_l.zip"
)
SFACE_URL = (
    "https://github.com/opencv/opencv_zoo/raw/main/models/"
    "face_recognition_sface/face_recognition_sface_2021dec.onnx"
)


@dataclass(frozen=True)
class ModelFile:
    folder: str
    name: str
    sha256: str | None = None
    url: str | None = None  # direct download
    archive_url: str | None = None  # zip that contains `name`
    manual: str | None = None  # how to obtain it when there is no download

    def path(self, models_dir: Path) -> Path:
        return models_dir / self.folder / self.name


DETECTOR = ModelFile(
    folder="buffalo_l",
    name="det_10g.onnx",
    sha256="5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91",
    archive_url=BUFFALO_L_ZIP,
)

RECOGNIZERS: dict[str, ModelFile] = {
    # ArcFace ResNet-50 trained on WebFace600K, 512-d.
    "arcface_r50": ModelFile(
        folder="buffalo_l",
        name="w600k_r50.onnx",
        sha256="4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43",
        archive_url=BUFFALO_L_ZIP,
    ),
    # SFace (sigmoid-constrained hypersphere loss), 128-d.
    "sface": ModelFile(
        folder="sface",
        name="face_recognition_sface_2021dec.onnx",
        sha256="0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
        url=SFACE_URL,
    ),
    # AdaFace IR-101 trained on WebFace12M, 512-d. Exported once from the official
    # PyTorch checkpoint (fixed batch of 1 for CoreML) so SPYDER never needs PyTorch.
    "adaface_ir101": ModelFile(
        folder="adaface",
        name="adaface_ir101_webface12m.onnx",
        sha256="e83194cfd105abc195215514ff529b9f39df378ef67ab43e3efe3340e47649a9",
        manual="Export it once with scripts/export_adaface_onnx.py (see its docstring).",
    ),
}


class ModelNotFoundError(RuntimeError):
    pass


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require(models_dir: Path, file: ModelFile) -> Path:
    """Path to an installed model file, or a clear message on how to get it."""
    path = file.path(models_dir)
    if not path.exists():
        how = file.manual or "Run: uv run spyderweb models download"
        raise ModelNotFoundError(f"Missing model {file.folder}/{file.name}. {how}")
    return path


def recognizer_file(model_name: str) -> ModelFile:
    if model_name not in RECOGNIZERS:
        raise ModelNotFoundError(f"Unknown recognition model {model_name!r}")
    return RECOGNIZERS[model_name]


def verify(models_dir: Path, file: ModelFile) -> None:
    if file.sha256 is None:
        return
    actual = sha256_of(file.path(models_dir))
    if actual != file.sha256:
        raise ModelNotFoundError(
            f"Checksum mismatch for {file.name}: expected {file.sha256}, got {actual}"
        )


def _fetch(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "spyderweb"})
    with urllib.request.urlopen(request, timeout=300) as response, target.open("wb") as out:
        shutil.copyfileobj(response, out)


def download(models_dir: Path, files: list[ModelFile], log=print) -> None:
    """Fetch every missing downloadable file, extract from archives, verify checksums."""
    missing = [f for f in files if not f.path(models_dir).exists()]
    for file in files:
        if file not in missing:
            try:
                verify(models_dir, file)
            except ModelNotFoundError as error:
                if not file.manual:
                    raise
                # A self-exported file can differ byte-for-byte (other PyTorch version).
                log(f"! {file.folder}/{file.name}: {error} (self-exported; check its accuracy)")
                continue
            log(f"✓ {file.folder}/{file.name} already present")

    for archive_url in sorted({f.archive_url for f in missing if f.archive_url}):
        wanted = [f for f in missing if f.archive_url == archive_url]
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "pack.zip"
            log(f"Downloading {archive_url}")
            _fetch(archive_url, archive)
            with zipfile.ZipFile(archive) as zf:
                members = {Path(m).name: m for m in zf.namelist()}
                for file in wanted:
                    if file.name not in members:
                        raise ModelNotFoundError(f"{file.name} not found in {archive_url}")
                    file.path(models_dir).parent.mkdir(parents=True, exist_ok=True)
                    with (
                        zf.open(members[file.name]) as src,
                        file.path(models_dir).open("wb") as dst,
                    ):
                        shutil.copyfileobj(src, dst)

    for file in missing:
        if file.url:
            log(f"Downloading {file.url}")
            file.path(models_dir).parent.mkdir(parents=True, exist_ok=True)
            _fetch(file.url, file.path(models_dir))

    for file in missing:
        if file.path(models_dir).exists():
            verify(models_dir, file)
            log(f"✓ {file.folder}/{file.name} downloaded and verified")
        elif file.manual:
            log(f"• {file.folder}/{file.name} needs a manual step: {file.manual}")
