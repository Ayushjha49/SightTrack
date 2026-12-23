"""Export the official AdaFace IR-101 (WebFace12M) checkpoint to ONNX, and verify it.

SPYDER runs AdaFace with onnxruntime, so PyTorch is only needed for this one-off
step. Run it in a throwaway environment (locally or on Google Colab):

    git clone https://github.com/mk-minchul/AdaFace.git            # model code (net.py)
    gdown 1dswnavflETcnAuplZj1IOKKP0eM8ITgT                         # IR-101 WebFace12M checkpoint
    python export_adaface_onnx.py adaface_ir101_webface12m.ckpt --repo AdaFace

then copy adaface_ir101_webface12m.onnx to models/adaface/ in the project.
Requires: torch, onnx, onnxscript, onnxruntime, numpy.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--repo", type=Path, required=True, help="cloned AdaFace repository")
    parser.add_argument("--output", type=Path, default=Path("adaface_ir101_webface12m.onnx"))
    args = parser.parse_args()

    import onnxruntime as ort
    import torch

    sys.path.insert(0, str(args.repo.resolve()))
    import net  # AdaFace's network definition

    model = net.build_model("ir_101")
    # weights_only: load tensors without executing arbitrary pickled code.
    state = torch.load(args.checkpoint, map_location="cpu", weights_only=True)["state_dict"]
    weights = {k.removeprefix("model."): v for k, v in state.items() if k.startswith("model.")}
    model.load_state_dict(weights)
    model.eval()

    class EmbeddingOnly(torch.nn.Module):
        """AdaFace returns (unit embedding, norm); keep only the embedding."""

        def __init__(self, inner: torch.nn.Module):
            super().__init__()
            self.inner = inner

        def forward(self, x: torch.Tensor) -> torch.Tensor:
            return self.inner(x)[0]

    wrapped = EmbeddingOnly(model).eval()
    # Fixed batch of one face: CoreML (Apple Neural Engine) runs a static-shape model
    # ~40x faster than a dynamic-batch one (4.7 ms vs ~190 ms per face on an M2).
    dummy = torch.randn(1, 3, 112, 112)
    torch.onnx.export(
        wrapped,
        (dummy,),
        str(args.output),
        input_names=["input"],
        output_names=["embedding"],
        opset_version=17,
        dynamo=False,
    )

    # Verify: ONNX must reproduce PyTorch on a fresh input.
    check = torch.randn(1, 3, 112, 112)
    with torch.no_grad():
        expected = wrapped(check).numpy()
    session = ort.InferenceSession(str(args.output), providers=["CPUExecutionProvider"])
    actual = session.run(None, {"input": check.numpy()})[0]
    max_diff = float(np.abs(expected - actual).max())
    print(f"Wrote {args.output} · embedding {actual.shape} · max |torch - onnx| = {max_diff:.2e}")
    if max_diff > 1e-3:
        sys.exit("ONNX output does not match PyTorch — do not use this file")


if __name__ == "__main__":
    main()
