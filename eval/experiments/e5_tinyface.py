"""E5 — natively low-resolution benchmark (TinyFace) vs our synthetic degradation.

Proposal §5.3: synthetic downsampling overstates achievable accuracy, so the
native benchmark is always reported alongside, and any divergence is reported,
not reconciled. Runs without the volunteer gallery.

Output: eval/results/e5_tinyface.csv (+ CMC plot)
"""

import sys

from common import Results, parser, setup

from spyderweb.evaluation.tinyface import identification_cmc, load_tinyface


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--max-distractors", type=int, default=None,
                   help="limit the 150k distractors for a quicker run")  # fmt: skip
    ctx = setup(p, needs_split=False)
    root = ctx.settings.paths.resolve(ctx.settings.paths.tinyface_dir)
    if not (root / "Testing_Set").exists():
        sys.exit(f"TinyFace not found in {root} (expects Testing_Set/Probe, Gallery_Match, …)")

    data = load_tinyface(root, ctx.args.max_distractors)
    print(f"{len(data.probes)} probes · {len(data.gallery_match)} gallery · "
          f"{len(data.distractors)} distractors")  # fmt: skip
    results = Results(ctx, "e5_tinyface")
    for name, engine in ctx.engines().items():
        curve = identification_cmc(engine.recognizer, data, max_rank=20)
        for rank, value in enumerate(curve, start=1):
            results.add(model=name, rank=rank, identification_rate=round(float(value), 4),
                        distractors=len(data.distractors))  # fmt: skip
    results.save()
    results.plot("rank", "identification_rate", "model", "E5 · TinyFace CMC")
    print("Compare rank-1 here with E2's resolution sweep at 12–16 px to quantify the gap.")


if __name__ == "__main__":
    main()
