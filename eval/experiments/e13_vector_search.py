"""E13 — Vector search: exact vs approximate FAISS indexes on real face embeddings.

SPYDER stores every indexed face of a recording in a FAISS vector index on disk
(exact inner product). This experiment measures how that store scales, and what
approximate indexes would buy at larger archives, using the real ArcFace R50
embeddings of all 242k QMUL-SurvFace test images (cached by E10) as the database.

For each database size and index type: build time, memory, query latency (one
query at a time, as the app searches) and recall@10 against exact search.

Output: eval/results/e13_vector_search.csv + e13_vector_search.png
"""

import sys
import time
from pathlib import Path

import faiss
import numpy as np
from common import Results, parser, plt, setup

from spyderweb.evaluation import survface as sf

SIZES = (10_000, 100_000, 242_453)
QUERIES = 1000
K = 10


def factories(n: int) -> dict[str, tuple[str, dict]]:
    nlist = int(4 * np.sqrt(n))
    return {
        "Flat (exact, used by SPYDER)": ("Flat", {}),
        "HNSW32 ef=64": ("HNSW32", {"efSearch": 64}),
        "HNSW32 ef=128": ("HNSW32", {"efSearch": 128}),
        f"IVF{nlist} nprobe=16": (f"IVF{nlist},Flat", {"nprobe": 16}),
        f"IVF{nlist} nprobe=64": (f"IVF{nlist},Flat", {"nprobe": 64}),
        f"IVF{nlist}-PQ64 nprobe=64": (f"IVF{nlist},PQ64", {"nprobe": 64}),
    }


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--model", default="arcface_r50")
    ctx = setup(p, needs_split=False)
    cache = ctx.settings.paths.resolve(ctx.settings.paths.index_cache_dir).parent / "survface"
    files = [cache / f"{ctx.args.model}_{s}.npy" for s in sf.SETS]
    if not all(f.exists() for f in files):
        sys.exit("No cached SurvFace embeddings. Run e10_survface.py first.")
    vectors = np.concatenate([np.load(f) for f in files]).astype(np.float32)
    rng = np.random.default_rng(0)
    vectors = vectors[rng.permutation(len(vectors))]
    queries, base = vectors[:QUERIES], vectors[QUERIES:]
    faiss.omp_set_num_threads(1)  # one query at a time on one core, like the app

    results = Results(ctx, "e13_vector_search")
    for n in SIZES:
        db = base[: min(n, len(base))]
        exact = faiss.IndexFlatIP(db.shape[1])
        exact.add(db)
        _, truth = exact.search(queries, K)
        for name, (factory, params) in factories(len(db)).items():
            index = faiss.index_factory(db.shape[1], factory, faiss.METRIC_INNER_PRODUCT)
            start = time.perf_counter()
            if not index.is_trained:
                index.train(db[rng.permutation(len(db))[:50_000]])
            index.add(db)
            build_s = time.perf_counter() - start
            for key, value in params.items():
                faiss.ParameterSpace().set_index_parameter(index, key, value)
            found, latencies = [], []
            for q in queries:
                t = time.perf_counter()
                _, ids = index.search(q[None], K)
                latencies.append(time.perf_counter() - t)
                found.append(ids[0])
            recall = np.mean([len(set(f) & set(t)) / K for f, t in zip(found, truth, strict=True)])
            results.add(
                database=len(db),
                index=name,
                recall_at_10=round(float(recall), 4),
                query_ms_median=round(float(np.median(latencies)) * 1000, 3),
                query_ms_p95=round(float(np.percentile(latencies, 95)) * 1000, 3),
                build_s=round(build_s, 2),
                memory_mb=round(faiss.serialize_index(index).nbytes / 1e6, 1),
            )
    results.save()
    _plot(results.rows, results.folder / "e13_vector_search.png")


def _plot(rows: list[dict], path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6, 4))
    for name in dict.fromkeys(r["index"].split(" nprobe")[0].split(" ef")[0] for r in rows):
        pts = [
            r for r in rows if r["index"].startswith(name) and r["database"] == rows[-1]["database"]
        ]
        ax.scatter(
            [r["query_ms_median"] for r in pts], [r["recall_at_10"] * 100 for r in pts], label=name
        )
    ax.set(
        xscale="log",
        xlabel="Median query time (ms, log, one core)",
        ylabel="Recall@10 vs exact (%)",
        title=f"E13 · Vector search over {rows[-1]['database']:,} face embeddings",
    )
    ax.grid(alpha=0.3, which="both")
    ax.legend(fontsize=7)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
