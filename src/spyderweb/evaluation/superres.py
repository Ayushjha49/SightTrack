"""Super-resolution before recognition (stretch experiment E9).

The literature warns that under heavy degradation generative SR can hallucinate a
plausible face that is not the person captured (proposal §4.1.2). E9 therefore
measures FPIR as well as FNIR: SR that "helps" by inventing faces is a failure.

- Bicubic: classical interpolation, the no-learning baseline.
- OnnxUpscaler: any ONNX image super-resolution model taking an RGB float
  tensor in [0, 1] (N, 3, H, W) and returning an upscaled one, e.g. Real-ESRGAN x4.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

import cv2
import numpy as np
import onnxruntime as ort


class Upscaler(Protocol):
    name: str

    def upscale(self, image: np.ndarray) -> np.ndarray: ...


class Bicubic:
    def __init__(self, factor: int = 4):
        self.factor = factor
        self.name = f"bicubic_x{factor}"

    def upscale(self, image: np.ndarray) -> np.ndarray:
        h, w = image.shape[:2]
        return cv2.resize(image, (w * self.factor, h * self.factor), interpolation=cv2.INTER_CUBIC)


class OnnxUpscaler:
    def __init__(self, path: Path, providers: list[str] | None = None, tile: int = 256):
        self.name = path.stem
        self.tile = tile
        self._session = ort.InferenceSession(
            str(path), providers=providers or ["CPUExecutionProvider"]
        )
        self._input = self._session.get_inputs()[0].name

    def _run(self, rgb: np.ndarray) -> np.ndarray:
        tensor = (rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
        out = self._session.run(None, {self._input: tensor})[0][0]
        return (np.clip(out, 0, 1).transpose(1, 2, 0) * 255).round().astype(np.uint8)

    def upscale(self, image: np.ndarray) -> np.ndarray:
        """Tile the image so large frames fit in memory."""
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        rows = []
        for y in range(0, h, self.tile):
            row = [
                self._run(rgb[y : y + self.tile, x : x + self.tile]) for x in range(0, w, self.tile)
            ]
            rows.append(np.concatenate(row, axis=1))
        return cv2.cvtColor(np.concatenate(rows, axis=0), cv2.COLOR_RGB2BGR)
