"""The consented volunteer gallery and its frozen evaluation split (WORKFLOW §5, M3).

Folder layout (data/ is never committed):

    data/gallery/
      VOL-001/
        ref.jpg                      the reference photo (ref_2.jpg, ref_3.jpg… optional, E3b)
        clip_2m_indoor_1.mp4         clips: clip_<distance>_<lighting>_<n>.mp4
        clip_5m_dim_1.mp4
        meta.yaml                    optional: gender, eyewear (self-reported, optional)
      VOL-002/ …
    data/distractors/*.jpg           face photos of people NOT in the gallery (e.g. LFW)

Assumption: each clip shows only its volunteer (other faces in it would be
counted as that volunteer). Record multi-person clips separately.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path

import yaml

PHOTO_SUFFIXES = (".jpg", ".jpeg", ".png")
VIDEO_SUFFIXES = (".mp4", ".mov", ".avi", ".mkv")


@dataclass(frozen=True)
class Clip:
    identity: str
    path: Path
    distance: str = ""
    lighting: str = ""


@dataclass(frozen=True)
class Volunteer:
    identity: str
    references: list[Path]  # ref.jpg first, then any ref_2.jpg, ref_3.jpg…
    clips: list[Clip]
    subgroup: dict[str, str] = field(default_factory=dict)

    @property
    def reference(self) -> Path:
        return self.references[0]


def _parse_clip(identity: str, path: Path) -> Clip:
    parts = path.stem.split("_")  # clip_<distance>_<lighting>_<n>
    distance = parts[1] if len(parts) > 2 else ""
    lighting = parts[2] if len(parts) > 3 else ""
    return Clip(identity, path, distance, lighting)


def load_gallery(root: Path) -> list[Volunteer]:
    volunteers = []
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        photos = [p for p in folder.iterdir() if p.suffix.lower() in PHOTO_SUFFIXES]
        refs = sorted(
            (p for p in photos if p.stem == "ref" or p.stem.startswith("ref_")),
            key=lambda p: (p.stem != "ref", p.stem),
        )
        if not refs:
            continue
        clips = [
            _parse_clip(folder.name, p)
            for p in sorted(folder.iterdir())
            if p.suffix.lower() in VIDEO_SUFFIXES
        ]
        meta_file = folder / "meta.yaml"
        meta = yaml.safe_load(meta_file.read_text()) if meta_file.exists() else {}
        subgroup = {k: str(v) for k, v in (meta or {}).items() if k in ("gender", "eyewear")}
        volunteers.append(Volunteer(folder.name, refs, clips, subgroup))
    return volunteers


def load_distractors(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return sorted(p for p in root.rglob("*") if p.suffix.lower() in PHOTO_SUFFIXES)


@dataclass(frozen=True)
class SplitPart:
    gallery: list[str]  # volunteers whose clips are searched (mated probes)
    withheld: list[str]  # volunteers whose clips are NOT searched (non-mated probes)


@dataclass(frozen=True)
class Split:
    validation: SplitPart
    test: SplitPart
    seed: int

    def part(self, name: str) -> SplitPart:
        if name not in ("validation", "test"):
            raise ValueError("split must be 'validation' or 'test'")
        return getattr(self, name)


def make_split(
    identities: list[str],
    validation_fraction: float = 0.3,
    withheld_fraction: float = 0.3,
    seed: int = 0,
) -> Split:
    """Split volunteers into validation/test, and each part into gallery/withheld."""
    shuffled = sorted(identities)
    random.Random(seed).shuffle(shuffled)
    n_val = max(1, round(len(shuffled) * validation_fraction))

    def divide(ids: list[str]) -> SplitPart:
        n_withheld = max(1, round(len(ids) * withheld_fraction)) if len(ids) > 1 else 0
        return SplitPart(gallery=sorted(ids[n_withheld:]), withheld=sorted(ids[:n_withheld]))

    return Split(divide(shuffled[:n_val]), divide(shuffled[n_val:]), seed)


def save_split(path: Path, split: Split) -> None:
    if path.exists():
        raise FileExistsError(f"{path} exists; the split is frozen once created")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "seed": split.seed,
        "validation": vars(split.validation),
        "test": vars(split.test),
    }
    path.write_text(json.dumps(data, indent=2))


def load_split(path: Path) -> Split:
    data = json.loads(path.read_text())
    return Split(SplitPart(**data["validation"]), SplitPart(**data["test"]), data["seed"])
