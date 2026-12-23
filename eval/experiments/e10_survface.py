"""E10 — QMUL-SurvFace: three models on native surveillance faces + threshold calibration.

Open-set identification as the official protocol (gallery templates, mated and
unmated probes). For each model:

- CMC (closed-set ranks of mated probes)
- official TPIR20 at FPIR 0.3 / 0.2 / 0.1 and the TPIR-vs-FPIR curve
- calibration: tau set on the validation identities' unmated probes for each target
  FPIR, then checked on the test identities (achieved FPIR, FNIR rank 1 and 20)

With --apply, the reliable calibrations are written to data/calibration.json, so
the app uses them instead of the provisional threshold.

Output: eval/results/e10_survface_{calibration,cmc,official}.csv + plots
"""

import sys
from pathlib import Path

import numpy as np
from common import Results, parser, plt, setup

from spyderweb.evaluation import survface as sf
from spyderweb.retrieval.threshold import calibrate, save_calibration

TARGETS = (0.1, 0.01, 0.001)
NAMES = {"arcface_r50": "ArcFace R50", "sface": "SFace", "adaface_ir101": "AdaFace IR-101"}


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--root", type=Path, default=Path("data/benchmarks/survface"))
    p.add_argument("--limit", type=int, default=None, help="images per set, for a smoke run")
    p.add_argument("--apply", action="store_true", help="write tau to data/calibration.json")
    ctx = setup(p, needs_split=False)
    root = ctx.settings.paths.resolve(ctx.args.root)
    data = sf.load_survface(root, ctx.args.limit)
    if not data.gallery:
        sys.exit(f"QMUL-SurvFace not found in {root}")
    print(f"{len(data.gallery)} gallery · {len(data.mated)} mated · {len(data.unmated)} unmated")

    cache = ctx.settings.paths.resolve(ctx.settings.paths.index_cache_dir).parent / "survface"
    tag = f"_n{ctx.args.limit}" if ctx.args.limit else ""
    calib, cmc_rows, official = (
        Results(ctx, "e10_survface_calibration"),
        Results(ctx, "e10_survface_cmc"),
        Results(ctx, "e10_survface_official"),
    )
    curves = {}
    gate = ctx.settings.recognition.quality_gate
    calibration_file = ctx.settings.paths.resolve(ctx.settings.paths.calibration_file)

    for name, engine in ctx.engines().items():
        print(f"\n{name}")
        vectors = [
            sf.cached_embeddings(engine.recognizer, paths, cache / f"{name}_{s}{tag}.npy")
            for s, paths in zip(sf.SETS, (data.gallery, data.mated, data.unmated), strict=True)
        ]
        scores = sf.search(data, *vectors)

        for rank, rate in enumerate(sf.cmc(scores), start=1):
            cmc_rows.add(model=name, rank=rank, identification_rate=round(float(rate), 4))

        for fpir in (0.3, 0.2, 0.1):
            tau = sf.threshold_at(scores.unmated_best, fpir)
            official.add(model=name, fpir=fpir, tau=round(tau, 4),
                         tpir20=round(1 - sf.fnir(scores, tau, 20), 4),
                         tpir1=round(1 - sf.fnir(scores, tau, 1), 4))  # fmt: skip
        curves[name] = sf.tpir_curve(scores)

        val_unmated = scores.unmated_best[scores.unmated_validation]
        test_unmated = scores.unmated_best[~scores.unmated_validation]
        test_mated = ~scores.mated_validation
        for target in TARGETS:
            cal = calibrate(val_unmated, target, name, gate)
            achieved = float((test_unmated >= cal.threshold).mean())
            calib.add(model=name, target_fpir=target, tau=round(cal.threshold, 4),
                      calibration_searches=cal.non_mated_searches, reliable=cal.reliable,
                      test_fpir=round(achieved, 5),
                      test_fnir_rank1=round(sf.fnir(scores, cal.threshold, 1, test_mated), 4),
                      test_fnir_rank20=round(sf.fnir(scores, cal.threshold, 20, test_mated), 4),
                      test_unmated=int(len(test_unmated)),
                      test_mated=int(test_mated.sum()))  # fmt: skip
            if ctx.args.apply and cal.reliable and not ctx.args.limit:
                save_calibration(calibration_file, cal)

    for results in (calib, cmc_rows, official):
        results.save()
    cmc_rows.plot("rank", "identification_rate", "model", "E10 · QMUL-SurvFace CMC")
    _plot_curves(curves, calib.folder / "e10_survface_tpir.png")
    if ctx.args.apply and not ctx.args.limit:
        print("Calibrations written to", ctx.settings.paths.calibration_file)


def _plot_curves(curves: dict, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6, 4))
    for name, (fpirs, tpirs) in curves.items():
        order = np.argsort(fpirs)
        ax.plot(fpirs[order], tpirs[order], label=NAMES.get(name, name))
    ax.set(xscale="log", xlim=(1e-3, 1), xlabel="FPIR (false alarm rate)",
           ylabel="TPIR@rank 20", title="E10 · QMUL-SurvFace open-set identification")  # fmt: skip
    ax.grid(alpha=0.3, which="both")
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
