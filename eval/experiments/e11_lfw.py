"""E11 — LFW verification, clean and under the degradation chain.

The standard LFW protocol (6000 pairs, 10 folds, threshold chosen on 9 folds and
tested on the 10th). To mirror SPYDER's one-shot setting, the first image of each
pair stays clean (the enrolment photo) and only the second image (the probe) is
degraded, with the same levels as the degradation sweep (Table 6.1).

Faces are detected and aligned once on the clean image; the degraded probe is
aligned with the same landmarks scaled to its size, so the sweep measures the
recogniser, not the detector.

Data: Kaggle `jessicali9530/lfw-dataset` extracted into data/benchmarks/lfw.

Output: eval/results/e11_lfw.csv + e11_lfw_resolution.png
"""

import csv
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
from common import Results, parser, plt, setup
from insightface.utils import face_align

from spyderweb.evaluation.degradation import CLEAN, Degradation

SWEEPS: list[tuple[str, str, list[float]]] = [
    ("interocular_px", "interocular_px", [64, 48, 32, 24, 16, 12, 8]),
    ("motion_blur", "motion_blur_px", [3, 5, 9, 15]),
    ("noise", "noise_sigma", [5, 10, 20]),
    ("jpeg", "jpeg_quality", [70, 50, 30, 15]),
    ("low_light", "gain", [0.6, 0.4, 0.2]),
]
CCTV_LIKE = {"interocular_px": 16, "motion_blur_px": 5, "noise_sigma": 5, "jpeg_quality": 50}
NAMES = {"arcface_r50": "ArcFace R50", "sface": "SFace", "adaface_ir101": "AdaFace IR-101"}


def read_pairs(root: Path) -> list[tuple[str, str, bool]]:
    """pairs.csv rows: (name, n1, n2) for same person, (name1, n1, name2, n2) otherwise."""
    folder = root / "lfw-deepfunneled" / "lfw-deepfunneled"
    path = lambda name, n: str(folder / name / f"{name}_{int(n):04d}.jpg")  # noqa: E731
    pairs = []
    with (root / "pairs.csv").open() as f:
        for row in list(csv.reader(f))[1:]:
            cells = [c for c in row if c]
            if len(cells) == 3:
                pairs.append((path(cells[0], cells[1]), path(cells[0], cells[2]), True))
            else:
                pairs.append((path(cells[0], cells[1]), path(cells[2], cells[3]), False))
    return pairs


def central_face(detector, image: np.ndarray):
    faces = detector.detect(image)
    if not faces:
        return None
    h, w = image.shape[:2]
    centre = np.array([w / 2, h / 2])
    return min(faces, key=lambda f: np.linalg.norm(f.landmarks.mean(axis=0) - centre))


def probe_crop(image: np.ndarray, landmarks: np.ndarray, iod: float, d: Degradation,
               target_iod: float | None) -> np.ndarray:  # fmt: skip
    if target_iod is not None:
        d = replace(d, scale=min(1.0, target_iod / iod))
    degraded = d.apply(image)
    scale = degraded.shape[1] / image.shape[1]
    return face_align.norm_crop(degraded, landmark=landmarks * scale)


def ten_fold(scores: np.ndarray, same: np.ndarray) -> float:
    """Mean accuracy over the 10 standard folds (600 pairs each, in file order)."""
    folds = np.arange(len(scores)) // (len(scores) // 10)
    accuracies = []
    for k in range(10):
        train, test = folds != k, folds == k
        candidates = np.unique(scores[train])
        best = max(candidates, key=lambda t: ((scores[train] >= t) == same[train]).mean())
        accuracies.append(((scores[test] >= best) == same[test]).mean())
    return float(np.mean(accuracies))


def tar_at_far(scores: np.ndarray, same: np.ndarray, far: float) -> float:
    impostor = np.sort(scores[~same])
    tau = impostor[int(np.ceil(len(impostor) * (1 - far))) - 1]
    return float((scores[same] > tau).mean())


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--root", type=Path, default=Path("data/benchmarks/lfw"))
    ctx = setup(p, needs_split=False)
    root = ctx.settings.paths.resolve(ctx.args.root)
    pairs = read_pairs(root)
    same = np.array([s for _, _, s in pairs])

    faces, images = {}, {}
    for path in dict.fromkeys(x for a, b, _ in pairs for x in (a, b)):
        image = cv2.imread(path)
        face = central_face(ctx.detector, image)
        if face is not None:
            faces[path], images[path] = face, image
    missed = sum(a not in faces or b not in faces for a, b, _ in pairs)
    print(f"{len(pairs)} pairs · faces found for {len(faces)} images · {missed} pairs skipped")
    keep = np.array([a in faces and b in faces for a, b, _ in pairs])
    pairs, same = [x for x, k in zip(pairs, keep, strict=True) if k], same[keep]
    clean_iod = np.median([faces[b].interocular_px for _, b, _ in pairs])

    conditions: list[tuple[str, float, Degradation, float | None]] = [("clean", 0, CLEAN, None)]
    for name, field, levels in SWEEPS:
        for level in levels:
            if field == "interocular_px":
                if level < clean_iod:  # LFW faces are ~43 px; larger levels equal "clean"
                    conditions.append((name, level, CLEAN, level))
            else:
                value = int(level) if field in ("motion_blur_px", "jpeg_quality") else level
                conditions.append((name, level, replace(CLEAN, **{field: value}), None))
    cctv = Degradation(motion_blur_px=5, noise_sigma=5, jpeg_quality=50)
    conditions.append(("cctv_like", 16, cctv, CCTV_LIKE["interocular_px"]))

    results = Results(ctx, "e11_lfw")
    for model, engine in ctx.engines().items():
        print(f"\n{model}")
        enrol = {a: engine.embed_crop(faces[a].crop) for a, _, _ in pairs}
        for name, level, degradation, target_iod in conditions:
            cache: dict[str, np.ndarray] = {}
            scores = []
            for a, b, _ in pairs:
                if b not in cache:
                    crop = (faces[b].crop if name == "clean" else
                            probe_crop(images[b], faces[b].landmarks, faces[b].interocular_px,
                                       degradation, target_iod))  # fmt: skip
                    cache[b] = engine.embed_crop(crop)
                scores.append(float(enrol[a] @ cache[b]))
            scores = np.array(scores)
            results.add(model=model, condition=name, level=level,
                        accuracy=round(ten_fold(scores, same), 4),
                        tar_at_far1e2=round(tar_at_far(scores, same, 1e-2), 4),
                        tar_at_far1e3=round(tar_at_far(scores, same, 1e-3), 4),
                        genuine_mean=round(float(scores[same].mean()), 4),
                        impostor_mean=round(float(scores[~same].mean()), 4),
                        pairs=len(scores), clean_probe_iod=round(float(clean_iod), 1))  # fmt: skip
    results.save()
    _plot_resolution(results.rows, results.folder / "e11_lfw_resolution.png")


def _plot_resolution(rows: list[dict], path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6, 4))
    for model in dict.fromkeys(r["model"] for r in rows):
        clean = next(r for r in rows if r["model"] == model and r["condition"] == "clean")
        sweep = [r for r in rows if r["model"] == model and r["condition"] == "interocular_px"]
        xs = [clean["clean_probe_iod"]] + [r["level"] for r in sweep]
        ys = [clean["accuracy"] * 100] + [r["accuracy"] * 100 for r in sweep]
        ax.plot(xs, ys, marker="o", label=NAMES.get(model, model))
    ax.axhline(50, color="grey", ls=":", lw=1)
    ax.set(xscale="log", xlabel="Probe interocular distance (px, log)", ylabel="LFW accuracy (%)",
           title="E11 · LFW accuracy vs probe resolution")  # fmt: skip
    ax.set_xticks([8, 12, 16, 24, 32, 48, 64])
    ax.get_xaxis().set_major_formatter(plt.matplotlib.ticker.ScalarFormatter())
    ax.grid(alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
