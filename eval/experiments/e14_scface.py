"""E14 — SCface: one mugshot per person vs real surveillance cameras.

SCface (130 subjects) is the closest public match to SPYDER's use: the gallery is a
single high-resolution frontal mugshot per person (one-shot enrolment) and the
probes are images from real surveillance cameras at three distances:

    distance 1 = 4.20 m (~12 px between the eyes), 2 = 2.60 m, 3 = 1.00 m
    cams 1-5 visible light, cams 6-7 infrared night mode

Two alignment modes per probe:
  pipeline  — SPYDER's detector (SCRFD) finds the face and landmarks (end to end);
              a probe whose face is not found counts as a miss.
  annotated — the dataset's hand-marked eyes / nose / mouth (recognition only).

Metrics per model, mode, distance and camera type:
  rank-1 / rank-5 closed-set identification (the standard SCface protocol), and
  open-set: half the subjects enrolled, the other half are strangers; detection
  rate (TPIR at rank 1) at 1% and 10% false alarms, averaged over 10 random halves.

Data: Kaggle `yazkarajih/scface` extracted into data/benchmarks/scface.
Output: eval/results/e14_scface.csv + e14_scface.png
"""

import sys
from pathlib import Path

import cv2
import numpy as np
from common import Results, parser, plt, setup
from skimage.transform import SimilarityTransform

NAMES = {"arcface_r50": "ArcFace R50", "sface": "SFace", "adaface_ir101": "AdaFace IR-101"}
DISTANCE_M = {1: 4.2, 2: 2.6, 3: 1.0}
# ArcFace 112x112 template: eyes, nose, centre of the two mouth corners.
TEMPLATE = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [56.1396, 92.2848]], np.float32
)


def read_annotations(folder: Path) -> dict[str, np.ndarray]:
    points = {}
    for file in folder.glob("*.txt"):
        for line in file.read_text().splitlines():
            cells = line.split()
            if len(cells) == 9 and cells[1].lstrip("-").isdigit():
                points[cells[0]] = np.array(cells[1:], np.float32).reshape(4, 2)
    return points


def annotated_crop(image: np.ndarray, points: np.ndarray) -> np.ndarray:
    transform = SimilarityTransform.from_estimate(points, TEMPLATE)
    return cv2.warpAffine(image, transform.params[:2], (112, 112), borderValue=0.0)


def pipeline_crop(detector, image: np.ndarray) -> np.ndarray | None:
    faces = detector.detect(image)
    if not faces:
        pad = image.shape[0] // 2  # head-only crops: give the detector some context
        faces = detector.detect(cv2.copyMakeBorder(image, pad, pad, pad, pad, cv2.BORDER_CONSTANT))
    return max(faces, key=lambda f: f.det_score).crop if faces else None


def identification(gallery: np.ndarray, probes: np.ndarray, truth: np.ndarray, found: np.ndarray):
    sims = probes @ gallery.T
    true = sims[np.arange(len(probes)), truth]
    rank = 1 + (sims > true[:, None]).sum(axis=1)
    rank[~found] = 10**6  # no face found = a miss
    return float((rank <= 1).mean()), float((rank <= 5).mean())


def open_set(gallery, probes, truth, found, fpirs=(0.01, 0.1), draws=10) -> dict:
    out = {f: [] for f in fpirs}
    n = len(gallery)
    for seed in range(draws):
        enrolled = np.random.default_rng(seed).permutation(n)[: n // 2]
        column = -np.ones(n, int)
        column[enrolled] = np.arange(len(enrolled))
        sims = probes @ gallery[enrolled].T
        best, top = sims.max(axis=1), sims.argmax(axis=1)
        best[~found] = -1.0
        mated = column[truth] >= 0
        for f in fpirs:
            stranger = np.sort(best[~mated])[::-1]
            tau = np.nextafter(stranger[int(np.floor(f * len(stranger)))], np.inf)
            hit = mated & (top == column[truth]) & (best >= tau) & found
            out[f].append(hit.sum() / mated.sum())
    return {f"tpir1_at_fpir{f:g}": round(float(np.mean(v)), 4) for f, v in out.items()}


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--root", type=Path, default=Path("data/benchmarks/scface"))
    ctx = setup(p, needs_split=False)
    base = ctx.settings.paths.resolve(ctx.args.root) / "SCface_database"
    if not base.exists():
        sys.exit(f"SCface not found in {base}")
    points = read_annotations(base)

    mugshots = sorted((base / "mugshot_frontal_original_all").glob("*.jpg"))
    subjects = [m.name.split("_")[0] for m in mugshots]
    index = {s: i for i, s in enumerate(subjects)}
    probes = sorted(
        p
        for d in (1, 2, 3)
        for p in (base / f"surveillance_cameras_distance_{d}").glob("cam_*/*.jpg")
    )

    enrol_crops = []
    for m in mugshots:
        image = cv2.imread(str(m))
        faces = ctx.detector.detect(image)
        face = max(faces, key=lambda f: f.area)
        enrol_crops.append(face.crop)

    crops = {"pipeline": [], "annotated": []}
    for path in probes:
        image = cv2.imread(str(path))
        crops["pipeline"].append(pipeline_crop(ctx.detector, image))
        crops["annotated"].append(annotated_crop(image, points[path.stem]))
    found = {
        "pipeline": np.array([c is not None for c in crops["pipeline"]]),
        "annotated": np.ones(len(probes), bool),
    }
    distance = np.array([int(p.stem.split("_")[2]) for p in probes])
    camera = np.array([int(p.stem.split("_")[1][3:]) for p in probes])
    truth = np.array([index[p.stem.split("_")[0]] for p in probes])
    groups = [
        (f"distance {d} ({DISTANCE_M[d]} m)", "visible", (distance == d) & (camera <= 5))
        for d in (1, 2, 3)
    ]
    groups += [
        ("all distances", "visible", camera <= 5),
        ("all distances", "infrared", camera >= 6),
    ]

    results = Results(ctx, "e14_scface")
    for model, engine in ctx.engines().items():
        print(f"\n{model}")
        gallery = engine.recognizer.embed(enrol_crops)
        for mode in ("pipeline", "annotated"):
            blank = np.zeros((112, 112, 3), np.uint8)
            vectors = engine.recognizer.embed([c if c is not None else blank for c in crops[mode]])
            for label, light, mask in groups:
                g = (gallery, vectors[mask], truth[mask], found[mode][mask])
                rank1, rank5 = identification(*g)
                results.add(
                    model=model,
                    alignment=mode,
                    probes=label,
                    cameras=light,
                    images=int(mask.sum()),
                    face_found=round(float(g[3].mean()), 4),
                    rank1=round(rank1, 4),
                    rank5=round(rank5, 4),
                    **open_set(*g),
                )
    results.save()
    _plot(results.rows, results.folder / "e14_scface.png")


def _plot(rows: list[dict], path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6, 4))
    models = list(dict.fromkeys(r["model"] for r in rows))
    labels = [f"{DISTANCE_M[d]} m" for d in (1, 2, 3)] + ["IR night"]
    width = 0.8 / len(models)
    for i, model in enumerate(models):
        pick = [r for r in rows if r["model"] == model and r["alignment"] == "pipeline"]
        values = [r["rank1"] * 100 for r in pick if r["probes"].startswith("distance")]
        values += [r["rank1"] * 100 for r in pick if r["cameras"] == "infrared"]
        xs = np.arange(len(labels)) + i * width
        ax.bar(xs, values, width, label=NAMES.get(model, model))
    ax.set_xticks(np.arange(len(labels)) + width * (len(models) - 1) / 2, labels)
    ax.set(
        ylabel="Rank-1 identification (%)",
        ylim=(0, 100),
        title="E14 · SCface: one mugshot vs surveillance cameras",
    )
    ax.grid(alpha=0.3, axis="y")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
