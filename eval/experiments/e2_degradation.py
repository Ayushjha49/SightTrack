"""E2 — degradation sweep × models: the principal result (WORKFLOW §9.2).

Each sweep varies one parameter (resolution, blur, noise, JPEG, light) with the
rest clean; footage is degraded, reference photos stay clean. The detection rate
is reported separately, so a face that is never found is not mistaken for a
recognition failure. Pose cannot be synthesised, so it is analysed on clean
footage by binning the yaw of each matching face.

Output: eval/results/e2_degradation.csv (+ one plot per sweep), e2_pose.csv
"""

from pathlib import Path

from common import Results, calibrated_tau, evaluate, parser, setup, summary

from spyderweb.evaluation.degradation import load_sweeps
from spyderweb.evaluation.metrics import fnir
from spyderweb.evaluation.protocol import clean_interocular

POSE_BINS = [(0, 15), (15, 30), (30, 45), (45, 90)]


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--sweeps", type=Path, default=Path("configs/sweeps/degradation.yaml"))
    ctx = setup(p)
    sweeps = load_sweeps(ctx.args.sweeps)
    results = Results(ctx, "e2_degradation")
    pose = Results(ctx, "e2_pose")

    for name, engine in ctx.engines().items():
        tau = calibrated_tau(ctx, name)
        clean_run, clean_gallery = evaluate(ctx, engine)
        clean_faces = clean_run.gallery_faces or 1
        iod = clean_interocular(clean_gallery)

        for low, high in POSE_BINS:
            group = [
                o for o in clean_run.outcomes
                if o.mated and o.true_yaw_deg is not None and low <= abs(o.true_yaw_deg) < high
            ]  # fmt: skip
            if group:
                pose.add(model=name, yaw_bin=f"{low}-{high}", searches=len(group),
                         fnir_at_calibrated_tau=round(fnir(group, tau), 4))  # fmt: skip

        for sweep in sweeps:
            for level in sweep.levels:

                def degradation_for(clip: Path, sweep=sweep, level=level, iod=iod):
                    return sweep.degradation_at(level, iod.get(clip, 0.0))

                run, _ = evaluate(ctx, engine, degradation_for=degradation_for)
                results.add(
                    model=name, sweep=sweep.name, parameter=sweep.parameter, level=level,
                    detection_rate=round(run.gallery_faces / clean_faces, 4),
                    **summary(run.outcomes, ctx.args.fpir, tau),
                )  # fmt: skip

    results.save()
    metric = f"fnir_at_fpir{ctx.args.fpir:g}"
    for sweep in sweeps:
        results.plot(
            "level", metric, "model", f"E2 · {sweep.name}", f"_{sweep.name}", sweep=sweep.name
        )
    pose.save()


if __name__ == "__main__":
    main()
