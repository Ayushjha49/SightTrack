"""E7 — FPIR and FNIR per self-reported subgroup (gender, eyewear), with group sizes.

Groups smaller than MIN_GROUP are flagged: their rates are too noisy to compare.
Distractor probes have no subgroup and appear as "unknown".

Output: eval/results/e7_subgroups.csv
"""

from common import Results, calibrated_tau, evaluate, parser, setup

from spyderweb.evaluation.metrics import fnir, fpir

ATTRIBUTES = ["gender", "eyewear"]
MIN_GROUP = 5


def main() -> None:
    ctx = setup(parser(__doc__))
    results = Results(ctx, "e7_subgroups")
    for name, engine in ctx.engines().items():
        tau = calibrated_tau(ctx, name)
        run, _ = evaluate(ctx, engine)
        for attribute in ATTRIBUTES:
            groups: dict[str, list] = {}
            for outcome in run.outcomes:
                group = (outcome.subgroup or {}).get(attribute, "unknown")
                groups.setdefault(group, []).append(outcome)
            for group, outcomes in sorted(groups.items()):
                mated = sum(o.mated for o in outcomes)
                non_mated = len(outcomes) - mated
                results.add(
                    model=name, attribute=attribute, group=group, threshold=round(tau, 4),
                    mated=mated, non_mated=non_mated,
                    fnir=round(fnir(outcomes, tau), 4), fpir=round(fpir(outcomes, tau), 4),
                    small_group=min(mated, non_mated) < MIN_GROUP,
                )  # fmt: skip
    results.save()


if __name__ == "__main__":
    main()
