"""Greedy IoU tracker: links face boxes across frames so one person = one track.

Good enough for faces moving past a fixed camera at ~5 fps. If tracks fragment
in real footage, swap for ByteTrack behind the same `update` interface.
"""

from __future__ import annotations

from dataclasses import dataclass

from spyderweb.types import BBox


def iou(a: BBox, b: BBox) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    if inter == 0:
        return 0.0
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / (area_a + area_b - inter)


@dataclass
class _Track:
    track_id: int
    bbox: BBox
    last_seen_s: float


class IouTracker:
    def __init__(self, iou_threshold: float = 0.3, max_gap_s: float = 1.0):
        self.iou_threshold = iou_threshold
        self.max_gap_s = max_gap_s
        self._tracks: list[_Track] = []
        self._next_id = 1

    def update(self, boxes: list[BBox], timestamp_s: float) -> list[int]:
        """Assign a track id to each box in this frame, in the same order as `boxes`."""
        self._tracks = [t for t in self._tracks if timestamp_s - t.last_seen_s <= self.max_gap_s]

        pairs = sorted(
            (
                (iou(track.bbox, box), ti, bi)
                for ti, track in enumerate(self._tracks)
                for bi, box in enumerate(boxes)
            ),
            reverse=True,
        )
        assigned: dict[int, int] = {}
        used_tracks: set[int] = set()
        for overlap, ti, bi in pairs:
            if overlap < self.iou_threshold:
                break
            if ti in used_tracks or bi in assigned:
                continue
            track = self._tracks[ti]
            track.bbox, track.last_seen_s = boxes[bi], timestamp_s
            assigned[bi] = track.track_id
            used_tracks.add(ti)

        for bi, box in enumerate(boxes):
            if bi not in assigned:
                track = _Track(self._next_id, box, timestamp_s)
                self._tracks.append(track)
                assigned[bi] = track.track_id
                self._next_id += 1

        return [assigned[bi] for bi in range(len(boxes))]
