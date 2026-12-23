"""Parameterised degradation chain that emulates surveillance capture (WORKFLOW §6.5).

Applied in the order a real camera would introduce them:
motion blur → resolution loss → illumination → sensor noise → JPEG compression.
Every step is deterministic for a given seed. Each sweep varies ONE parameter
with the others at their clean values.

Limitation (proposal §5.3): synthetic downsampling of clean video overstates
achievable accuracy versus native low-resolution capture, so results are always
reported next to a natively low-resolution benchmark (TinyFace / QMUL-SurvFace).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path

import cv2
import numpy as np
import yaml


@dataclass(frozen=True)
class Degradation:
    scale: float = 1.0  # resolution factor (<1 shrinks the frame)
    motion_blur_px: int = 0  # length of a horizontal motion-blur kernel
    noise_sigma: float = 0.0  # Gaussian sensor noise, in 0–255 units
    jpeg_quality: int = 100  # 100 = no compression step
    gain: float = 1.0  # illumination multiplier (<1 darker)
    gamma: float = 1.0  # >1 crushes shadows further
    seed: int = 0

    @property
    def is_clean(self) -> bool:
        return self == Degradation(seed=self.seed)

    def label(self) -> str:
        """Short, filesystem-safe id used in cache keys and result files."""
        clean = Degradation()
        parts = [
            f"{k}{v:g}" for k, v in asdict(self).items() if k != "seed" and v != getattr(clean, k)
        ]
        return "_".join(parts) or "clean"

    def apply(self, image: np.ndarray, frame_index: int = 0) -> np.ndarray:
        out = image
        if self.motion_blur_px > 1:
            kernel = np.zeros((self.motion_blur_px, self.motion_blur_px), np.float32)
            kernel[self.motion_blur_px // 2, :] = 1.0 / self.motion_blur_px
            out = cv2.filter2D(out, -1, kernel)
        if self.scale != 1.0:
            h, w = out.shape[:2]
            size = (max(8, round(w * self.scale)), max(8, round(h * self.scale)))
            out = cv2.resize(out, size, interpolation=cv2.INTER_AREA)
        if self.gain != 1.0 or self.gamma != 1.0:
            normalised = (out.astype(np.float32) / 255.0) * self.gain
            out = (np.clip(normalised, 0, 1) ** self.gamma * 255.0).astype(np.uint8)
        if self.noise_sigma > 0:
            rng = np.random.default_rng(self.seed * 1_000_003 + frame_index)
            noise = rng.normal(0.0, self.noise_sigma, out.shape)
            out = np.clip(out.astype(np.float32) + noise, 0, 255).astype(np.uint8)
        if self.jpeg_quality < 100:
            ok, encoded = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality])
            if ok:
                out = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
        return out


CLEAN = Degradation()


def scale_for_interocular(clean_interocular_px: float, target_px: float) -> float:
    """Resolution factor that brings a clip's typical eye distance to `target_px`."""
    if clean_interocular_px <= 0:
        return 1.0
    return min(1.0, target_px / clean_interocular_px)


@dataclass(frozen=True)
class Sweep:
    """One parameter swept over several levels."""

    name: str
    parameter: str  # a Degradation field, or "interocular_px" (converted to scale per clip)
    levels: list[float]

    def degradation_at(
        self, level: float, clean_interocular_px: float | None = None
    ) -> Degradation:
        if self.parameter == "interocular_px":
            if clean_interocular_px is None:
                raise ValueError("interocular sweeps need the clip's clean interocular distance")
            return replace(CLEAN, scale=scale_for_interocular(clean_interocular_px, level))
        value = int(level) if self.parameter in ("motion_blur_px", "jpeg_quality") else level
        return replace(CLEAN, **{self.parameter: value})

    def degradations(
        self, clean_interocular_px: float | None = None
    ) -> list[tuple[float, Degradation]]:
        return [(level, self.degradation_at(level, clean_interocular_px)) for level in self.levels]


def load_sweeps(path: Path) -> list[Sweep]:
    data = yaml.safe_load(path.read_text())
    return [Sweep(name, s["parameter"], list(s["levels"])) for name, s in data["sweeps"].items()]


def yaw_proxy(landmarks: np.ndarray) -> float:
    """Approximate head yaw in degrees from 5 landmarks (nose offset from the eye midpoint).

    Used to bin pose (0–15°, 15–30°, …) since pose cannot be synthesised.
    """
    left_eye, right_eye, nose = landmarks[0], landmarks[1], landmarks[2]
    eye_distance = float(np.linalg.norm(right_eye - left_eye))
    if eye_distance == 0:
        return 0.0
    offset = (nose[0] - (left_eye[0] + right_eye[0]) / 2) / eye_distance
    return float(np.degrees(np.arcsin(np.clip(offset * 2, -1, 1))))
