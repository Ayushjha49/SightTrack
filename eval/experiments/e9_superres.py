"""E9 (stretch) — does super-resolution before recognition help, or hallucinate?

Footage is degraded to low resolution, then upscaled (bicubic baseline, and an
ONNX SR model if given) before detection. Reports FNIR *and* FPIR: if FPIR rises,
SR is inventing faces that match the wrong people.

    uv run --group eval python eval/experiments/e9_superres.py \
        --sr-model models/sr/realesrgan_x4.onnx

Output: eval/results/e9_superres.csv
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from common import Results, calibrated_tau, evaluate, parser, setup, summary

from spyderweb.evaluation.degradation import Degradation, scale_for_interocular
from spyderweb.evaluation.protocol import clean_interocular
from spyderweb.evaluation.superres import Bicubic, OnnxUpscaler, Upscaler

LEVELS_PX = [16, 12, 8]


@dataclass(frozen=True)
class DegradeThenUpscale:
    """Degradation-compatible: degrade, then restore resolution with an upscaler."""

    degradation: Degradation
    upscaler: Upscaler

    def label(self) -> str:
        return f"{self.degradation.label()}_sr-{self.upscaler.name}"

    def apply(self, image: np.ndarray, frame_index: int = 0) -> np.ndarray:
        return self.upscaler.upscale(self.degradation.apply(image, frame_index))


def main() -> None:
    p = parser(__doc__)
    p.add_argument("--sr-model", type=Path, default=None, help="ONNX super-resolution model")
    ctx = setup(p)
    upscalers: list[Upscaler | None] = [None, Bicubic(4)]
    if ctx.args.sr_model:
        upscalers.append(OnnxUpscaler(ctx.args.sr_model))
    else:
        print("No --sr-model given: running the bicubic baseline only.")

    results = Results(ctx, "e9_superres")
    for name, engine in ctx.engines().items():
        tau = calibrated_tau(ctx, name)
        _, clean_gallery = evaluate(ctx, engine)
        iod = clean_interocular(clean_gallery)
        for px in LEVELS_PX:
            for upscaler in upscalers:

                def degradation_for(clip, px=px, upscaler=upscaler, iod=iod):
                    low = Degradation(scale=scale_for_interocular(iod.get(clip, 0.0), px))
                    return low if upscaler is None else DegradeThenUpscale(low, upscaler)

                run, _ = evaluate(ctx, engine, degradation_for=degradation_for)
                results.add(model=name, interocular_px=px,
                            upscaler=upscaler.name if upscaler else "none",
                            **summary(run.outcomes, ctx.args.fpir, tau))  # fmt: skip
    results.save()


if __name__ == "__main__":
    main()
