"""E12 — QMUL-SurvFace under SPYDER's operating conditions (reuses E10's embeddings).

E10 follows the official protocol: 3,000 enrolled identities, one template each,
every probe image searched on its own. SPYDER runs differently, so this script
measures the same data the way the app uses it:

1. Watchlist size: an operator arms a handful of subjects, not 3,000. N identities
   are drawn at random (10 draws); probes of everyone else become non-mated.
2. Enrolment: one photo (one-shot, as in the app) vs the mean of all gallery photos.
3. Tracks: the app matches a track, not a single frame. Probe images of one person
   on one camera are averaged in groups of k (k = 1 is the single-image protocol).
4. Fusion: mean cosine of two or three models (concatenated unit vectors).
5. Probe face size: results by face height bin (a proxy for interocular distance).

Every operating point reports rank-1 identification rate (closed set) and TPIR at
rank 1 for FPIR 1% and 10% (threshold set on that draw's non-mated searches, as the
official open-set protocol does).

Run E10 first (it caches the embeddings in data/cache/survface).
Output: eval/results/e12_survface_{watchlist,tracks,fusion,size}.csv + plots
"""

import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from common import Results, parser, plt, setup
from PIL import Image

from spyderweb.evaluation import survface as sf

NAMES = {"arcface_r50": "ArcFace R50", "sface": "SFace", "adaface_ir101": "AdaFace IR-101"}
WATCHLISTS = (1, 5, 10, 50, 100, 500, 3000)
DRAWS = 10
TRACK_K = (1, 3, 5, 10, 20)
FPIRS = (0.01, 0.1)


def metrics(templates, mated, mated_col, unmated) -> dict:
    """Rank-1 and TPIR@rank-1 at each FPIR for one search set-up."""
    sims = mated @ templates.T
    true = sims[np.arange(len(mated)), mated_col]
    top1 = sims.argmax(axis=1) == mated_col
    best = np.concatenate(
        [(unmated[s : s + 8192] @ templates.T).max(1) for s in range(0, len(unmated), 8192)]
    )
    row = {"rank1": float(top1.mean())}
    for fpir in FPIRS:
        tau = sf.threshold_at(best, fpir)
        row[f"tpir1_at_fpir{fpir:g}"] = float((top1 & (true >= tau)).mean())
    return row


def average(rows: list[dict]) -> dict:
    return {k: round(float(np.mean([r[k] for r in rows])), 4) for k in rows[0]}


def unit(x: np.ndarray) -> np.ndarray:
    return x / np.linalg.norm(x, axis=1, keepdims=True)


class Data:
    def __init__(self, survface: sf.SurvFaceSet, gallery, mated, unmated):
        self.g, self.m, self.u = gallery, mated, unmated
        self.g_ids = np.array([sf.identity_of(p) for p in survface.gallery])
        self.m_ids = np.array([sf.identity_of(p) for p in survface.mated])
        self.m_cams = np.array(["_".join(p.stem.split("_")[:2]) for p in survface.mated])
        self.u_cams = np.array(["_".join(p.stem.split("_")[:2]) for p in survface.unmated])
        self.ids = sorted(set(self.g_ids))

    def templates(self, ids, rng, one_shot: bool) -> np.ndarray:
        rows = []
        for identity in ids:
            vectors = self.g[self.g_ids == identity]
            rows.append(vectors[rng.integers(len(vectors))] if one_shot else vectors.mean(axis=0))
        return unit(np.stack(rows))

    def watchlist(self, n: int, one_shot: bool, rng, mated_mask=None) -> dict:
        ids = list(rng.choice(self.ids, size=n, replace=False)) if n < len(self.ids) else self.ids
        templates = self.templates(ids, rng, one_shot)
        column = {identity: i for i, identity in enumerate(ids)}
        on_list = np.isin(self.m_ids, ids)
        mask = on_list if mated_mask is None else on_list & mated_mask
        off = self.m[~on_list]
        unmated = np.concatenate([self.u, off[rng.permutation(len(off))[:60000]]])
        cols = np.array([column[i] for i in self.m_ids[mask]])
        return metrics(templates, self.m[mask], cols, unmated)


def tracks(vectors, groups, k, rng) -> tuple[np.ndarray, np.ndarray]:
    """Average each person-camera group's images in random chunks of k (a simulated track)."""
    by_group = defaultdict(list)
    for i, g in enumerate(groups):
        by_group[g].append(i)
    out, owner = [], []
    for g, idx in by_group.items():
        idx = rng.permutation(idx)
        for s in range(0, len(idx) - k + 1, k):
            out.append(vectors[idx[s : s + k]].mean(axis=0))
            owner.append(g.split("_")[0])
    return unit(np.stack(out)), np.array(owner)


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--root", type=Path, default=Path("data/benchmarks/survface"))
    ctx = setup(p, needs_split=False)
    survface = sf.load_survface(ctx.settings.paths.resolve(ctx.args.root))
    cache = ctx.settings.paths.resolve(ctx.settings.paths.index_cache_dir).parent / "survface"
    vectors = {}
    for model in ctx.args.models:
        files = [cache / f"{model}_{s}.npy" for s in sf.SETS]
        if all(f.exists() for f in files):
            vectors[model] = [np.load(f) for f in files]
    if not vectors:
        sys.exit("No cached SurvFace embeddings. Run e10_survface.py first.")
    data = {m: Data(survface, *v) for m, v in vectors.items()}
    for combo in (("arcface_r50", "adaface_ir101"), ("arcface_r50", "sface", "adaface_ir101")):
        if all(m in vectors for m in combo):
            fused = [unit(np.concatenate([vectors[m][i] for m in combo], axis=1)) for i in range(3)]
            data["+".join(combo)] = Data(survface, *fused)

    watch, track_rows, size_rows = (
        Results(ctx, f"e12_survface_{n}") for n in ("watchlist", "tracks", "size")
    )

    for model, d in data.items():
        print(f"\n{model}")
        for one_shot in (True, False):
            for n in WATCHLISTS:
                draws = DRAWS if n < len(d.ids) else 1
                rows = [
                    d.watchlist(n, one_shot, np.random.default_rng(seed)) for seed in range(draws)
                ]
                watch.add(
                    model=model,
                    enrolment="one photo" if one_shot else "all photos",
                    watchlist=n,
                    draws=draws,
                    **average(rows),
                )

        for k in TRACK_K:
            rng = np.random.default_rng(k)
            m_vec, m_own = tracks(d.m, d.m_cams, k, rng)
            u_vec, _ = tracks(d.u, d.u_cams, k, rng)
            for n in (100, 3000):
                rows = []
                for seed in range(DRAWS if n < len(d.ids) else 1):
                    r = np.random.default_rng(100 + seed)
                    ids = list(r.choice(d.ids, n, replace=False)) if n < len(d.ids) else d.ids
                    col = {identity: i for i, identity in enumerate(ids)}
                    on = np.isin(m_own, ids)
                    unmated = np.concatenate([u_vec, m_vec[~on]])
                    templates = d.templates(ids, r, one_shot=False)
                    rows.append(
                        metrics(
                            templates, m_vec[on], np.array([col[i] for i in m_own[on]]), unmated
                        )
                    )
                track_rows.add(
                    model=model,
                    frames_per_track=k,
                    watchlist=n,
                    mated_tracks=int(np.isin(m_own, ids).sum()),
                    **average(rows),
                )

    heights = np.array([Image.open(p).size[1] for p in survface.mated])
    bins = [(0, 16), (16, 24), (24, 32), (32, 1000)]
    for model, d in data.items():
        for lo, hi in bins:
            mask = (heights >= lo) & (heights < hi)
            rows = [d.watchlist(100, False, np.random.default_rng(s), mask) for s in range(DRAWS)]
            size_rows.add(
                model=model,
                face_height=f"{lo}-{hi if hi < 1000 else ''}",
                share_of_probes=round(float(mask.mean()), 3),
                **average(rows),
            )

    for results in (watch, track_rows, size_rows):
        results.save()
    _plot(
        watch.rows,
        "watchlist",
        "tpir1_at_fpir0.01",
        "enrolment",
        "all photos",
        "Watchlist size (log)",
        watch.folder / "e12_survface_watchlist.png",
        log=True,
    )
    _plot(
        track_rows.rows,
        "frames_per_track",
        "tpir1_at_fpir0.01",
        "watchlist",
        100,
        "Frames averaged per probe track",
        watch.folder / "e12_survface_tracks.png",
    )


def _plot(rows, x, y, key, value, xlabel, path, log=False) -> None:
    fig, ax = plt.subplots(figsize=(6, 4))
    for model in dict.fromkeys(r["model"] for r in rows):
        pts = [(r[x], r[y] * 100) for r in rows if r["model"] == model and r[key] == value]
        label = " + ".join(NAMES.get(m, m) for m in model.split("+"))
        ax.plot(*zip(*pts, strict=True), marker="o", label=label)
    if log:
        ax.set_xscale("log")
    ax.set(
        xlabel=xlabel,
        ylabel="Detection rate at 1% false alarms (%)",
        title="E12 · QMUL-SurvFace, SPYDER operating conditions",
    )
    ax.grid(alpha=0.3, which="both")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
