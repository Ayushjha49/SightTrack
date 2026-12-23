"""Find local cameras by name, so "the laptop camera" is not just whatever is camera 0.

Virtual cameras (OBS, Zoom, Continuity Camera) often take index 0 on macOS. On
macOS the names and indexes come from AVFoundation via ffmpeg when it is
installed (same ordering as OpenCV); otherwise indexes are probed and unnamed.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
from dataclasses import dataclass

import cv2

BUILT_IN_HINTS = ("facetime", "built-in", "integrated", "internal")
VIRTUAL_HINTS = ("obs", "virtual", "zoom", "snap camera", "capture screen", "desk view")
MAX_PROBE = 4


@dataclass(frozen=True)
class CameraDevice:
    index: int
    name: str

    @property
    def is_virtual(self) -> bool:
        return any(h in self.name.lower() for h in VIRTUAL_HINTS)

    @property
    def is_built_in(self) -> bool:
        return any(h in self.name.lower() for h in BUILT_IN_HINTS)


def _avfoundation_devices() -> list[CameraDevice] | None:
    if platform.system() != "Darwin" or shutil.which("ffmpeg") is None:
        return None
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
            capture_output=True, text=True, timeout=10,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    video = result.stderr.split("audio devices")[0]
    devices = [
        CameraDevice(int(i), name.strip()) for i, name in re.findall(r"\[(\d+)\] (.+)", video)
    ]
    return [d for d in devices if not d.name.lower().startswith("capture screen")]


def _probed_devices() -> list[CameraDevice]:
    devices = []
    for index in range(MAX_PROBE):
        capture = cv2.VideoCapture(index)
        if capture.isOpened():
            devices.append(CameraDevice(index, f"Camera {index}"))
        capture.release()
    return devices


def list_cameras() -> list[CameraDevice]:
    found = _avfoundation_devices()
    return found if found is not None else _probed_devices()


def built_in_camera_index(devices: list[CameraDevice] | None = None) -> int:
    """The laptop's own camera: a built-in by name, else the first non-virtual, else 0."""
    devices = list_cameras() if devices is None else devices
    for device in devices:
        if device.is_built_in:
            return device.index
    for device in devices:
        if not device.is_virtual:
            return device.index
    return 0
