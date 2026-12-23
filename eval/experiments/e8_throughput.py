"""E8 — throughput and latency on this machine.

- Processing speed: detect + quality + embed per frame (frames/s), per model.
- Time to index one hour of video at the configured sampling rate.
- Search latency p50/p95 over an index of a given size.

Works on any video (--video); the gallery is not needed.
Output: eval/results/e8_throughput.csv
"""

import time
from itertools import islice
from pathlib import Path

import numpy as np
from common import Results, parser, setup

from spyderweb.retrieval.index import FaceIndex
from spyderweb.sources.video import sample_frames

SEARCHES = 200


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--video", type=Path, required=True, help="any recorded clip with faces")
    p.add_argument("--frames", type=int, default=50, help="frames to time")
    p.add_argument("--index-size", type=int, default=50_000, help="faces in the search benchmark")
    ctx = setup(p, needs_split=False)
    sample_fps = ctx.settings.scan.sample_fps
    frames = [f.image for f in islice(sample_frames(ctx.args.video, sample_fps), ctx.args.frames)]
    results = Results(ctx, "e8_throughput")

    for name, engine in ctx.engines().items():
        engine.analyze(frames[0])  # warm-up (CoreML compiles on first use)
        started = time.perf_counter()
        faces = sum(len(engine.analyze(frame)) for frame in frames)
        per_frame = (time.perf_counter() - started) / len(frames)
        search_p50, search_p95 = search_latency(engine.dim, ctx.args.index_size)
        results.add(
            model=name,
            backend=engine.recognizer.backend,
            detector_backend=engine.detector.providers[0],
            frame_size=f"{frames[0].shape[1]}x{frames[0].shape[0]}",
            faces_per_frame=round(faces / len(frames), 2),
            ms_per_frame=round(per_frame * 1000, 1),
            processing_fps=round(1 / per_frame, 2),
            live_realtime=1 / per_frame >= sample_fps,
            minutes_to_index_1h=round(3600 * sample_fps * per_frame / 60, 1),
            index_size=ctx.args.index_size,
            search_ms_p50=search_p50,
            search_ms_p95=search_p95,
        )
    results.save()


def search_latency(dim: int, size: int) -> tuple[float, float]:
    rng = np.random.default_rng(0)
    index = FaceIndex(dim)
    vectors = rng.normal(size=(size, dim)).astype(np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    for i, v in enumerate(vectors):
        index.add(v, source_id="bench", frame_index=i, timestamp_s=i / 5, track_id=i // 20,
                  bbox=(0, 0, 1, 1), quality=1.0)  # fmt: skip
    timings = []
    for query in vectors[:SEARCHES]:
        started = time.perf_counter()
        index.search(query, k=20)
        timings.append((time.perf_counter() - started) * 1000)
    return round(float(np.percentile(timings, 50)), 3), round(float(np.percentile(timings, 95)), 3)


if __name__ == "__main__":
    main()
