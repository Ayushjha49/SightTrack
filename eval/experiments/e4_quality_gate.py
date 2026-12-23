"""E4 — quality gate sweep and error-versus-reject curve (ERC).

Part 1: rebuild the footage index at several minimum-quality gates and report
FNIR/FPIR and how many faces the gate drops.
Part 2: ERC on ungated data — FNIR after rejecting the lowest-quality fraction
of mated searches. A useful quality score makes the curve fall.

Output: eval/results/e4_quality_gate.csv, e4_erc.csv (+ plots)
"""

from common import Results, calibrated_tau, evaluate, parser, setup, summary

from spyderweb.evaluation.metrics import error_vs_reject

GATES = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--gates", nargs="+", type=float, default=GATES)
    ctx = setup(p)
    gates = Results(ctx, "e4_quality_gate")
    erc = Results(ctx, "e4_erc")

    for name in ctx.args.models:
        ungated_faces = None
        for gate in ctx.args.gates:
            settings = ctx.with_gate(gate)
            engines = ctx.engines(settings)
            if name not in engines:
                break
            run, _ = evaluate(ctx, engines[name], settings=settings)
            ungated_faces = ungated_faces or run.gallery_faces or 1
            tau = calibrated_tau(ctx, name)
            gates.add(model=name, quality_gate=gate,
                      faces_kept=round(run.gallery_faces / ungated_faces, 4),
                      **summary(run.outcomes, ctx.args.fpir, tau))  # fmt: skip
            if gate == 0.0:
                for fraction, error in error_vs_reject(run.outcomes, tau):
                    erc.add(model=name, rejected_fraction=fraction, fnir=round(error, 4))

    gates.save()
    gates.plot("quality_gate", f"fnir_at_fpir{ctx.args.fpir:g}", "model", "E4 · quality gate")
    erc.save()
    erc.plot("rejected_fraction", "fnir", "model", "E4 · error versus reject")


if __name__ == "__main__":
    main()
