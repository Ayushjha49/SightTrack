"""E3 — augmented enrolment: K views of the one reference photo, at clean and degraded levels.
E3b (--photos) — one photo vs several photos per volunteer (needs ref_2.jpg, ref_3.jpg…).

Output: eval/results/e3_enrolment.csv (+ plot), e3b_multiphoto.csv
"""

from common import Results, calibrated_tau, evaluate, parser, setup, summary

from spyderweb.evaluation.degradation import Degradation, scale_for_interocular
from spyderweb.evaluation.protocol import clean_interocular

K_VALUES = [1, 5, 10, 20]


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--photos", nargs="+", type=int, default=None,
                   help="run E3b with these photo counts, e.g. --photos 1 3")  # fmt: skip
    ctx = setup(p)
    if ctx.args.photos:
        multiphoto(ctx)
        return

    results = Results(ctx, "e3_enrolment")
    for name, engine in ctx.engines().items():
        tau = calibrated_tau(ctx, name)
        _, clean_gallery = evaluate(ctx, engine)
        iod = clean_interocular(clean_gallery)
        conditions = {
            "clean": lambda clip: None,
            "16px": lambda clip, iod=iod: Degradation(
                scale=scale_for_interocular(iod.get(clip, 0.0), 16)
            ),
            "blur9": lambda clip: Degradation(motion_blur_px=9),
        }
        for condition, degradation_for in conditions.items():
            for k in K_VALUES:
                run, _ = evaluate(ctx, engine, degradation_for=degradation_for, k_views=k)
                results.add(model=name, condition=condition, k_views=k,
                            **summary(run.outcomes, ctx.args.fpir, tau))  # fmt: skip
    results.save()
    metric = f"fnir_at_fpir{ctx.args.fpir:g}"
    for condition in ("clean", "16px", "blur9"):
        results.plot("k_views", metric, "model", f"E3 · K views ({condition})", f"_{condition}",
                     condition=condition)  # fmt: skip


def multiphoto(ctx) -> None:
    usable = [v for v in ctx.volunteers if len(v.references) >= max(ctx.args.photos)]
    print(f"{len(usable)} volunteer(s) have ≥ {max(ctx.args.photos)} reference photos")
    results = Results(ctx, "e3b_multiphoto")
    for name, engine in ctx.engines().items():
        tau = calibrated_tau(ctx, name)
        for n in ctx.args.photos:
            run, _ = evaluate(ctx, engine, photos_per_probe=n)
            results.add(model=name, photos=n, **summary(run.outcomes, ctx.args.fpir, tau))
    results.save()


if __name__ == "__main__":
    main()
