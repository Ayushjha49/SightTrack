"""E1 — clean baseline for every model (K=1, no degradation).

Output: eval/results/e1_baseline.csv (+ CMC plot)
"""

from common import Results, calibrated_tau, evaluate, parser, setup, summary

from spyderweb.evaluation.metrics import cmc


def main() -> None:
    ctx = setup(parser(__doc__))
    results = Results(ctx, "e1_baseline")
    curves = Results(ctx, "e1_cmc")
    for name, engine in ctx.engines().items():
        run, _ = evaluate(ctx, engine, k_views=1)
        tau = calibrated_tau(ctx, name)
        results.add(
            model=name,
            skipped_probes=len(run.skipped_probes),
            gallery_faces=run.gallery_faces,
            **summary(run.outcomes, ctx.args.fpir, tau),
        )
        for rank, value in enumerate(cmc(run.outcomes, 20), start=1):
            curves.add(model=name, rank=rank, identification_rate=round(float(value), 4))
    results.save()
    curves.save()
    curves.plot("rank", "identification_rate", "model", "E1 · CMC on clean footage")


if __name__ == "__main__":
    main()
