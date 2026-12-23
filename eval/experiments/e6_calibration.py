"""E6 — does the threshold calibrated on validation hold on the unseen test split?

For each target FPIR: τ from validation non-mated searches, then on test report
achieved FPIR (should be ≈ target), FNIR, and the correct-abstention rate
(non-mated searches that correctly returned "no match").

Output: eval/results/e6_calibration.csv
"""

from common import Results, evaluate, parser, setup

from spyderweb.evaluation.metrics import fnir, fpir
from spyderweb.retrieval.threshold import calibrate

TARGETS = [0.001, 0.01, 0.05]


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--targets", nargs="+", type=float, default=TARGETS)
    ctx = setup(p)
    results = Results(ctx, "e6_calibration")
    gate = ctx.settings.recognition.quality_gate

    for name, engine in ctx.engines().items():
        validation, _ = evaluate(ctx, engine, part="validation")
        test, _ = evaluate(ctx, engine, part="test")
        non_mated = [o.best_score if o.best_score is not None else -1.0
                     for o in validation.outcomes if not o.mated]  # fmt: skip
        for target in ctx.args.targets:
            c = calibrate(non_mated, target, name, gate)
            achieved = fpir(test.outcomes, c.threshold)
            results.add(
                model=name,
                target_fpir=target,
                threshold=round(c.threshold, 4),
                validation_non_mated=c.non_mated_searches,
                reliable=c.reliable,
                test_fpir=round(achieved, 4),
                test_correct_abstention=round(1 - achieved, 4),
                test_fnir=round(fnir(test.outcomes, c.threshold), 4),
                test_non_mated=sum(not o.mated for o in test.outcomes),
            )
    results.save()


if __name__ == "__main__":
    main()
