"""Alert hours: when a camera's new sightings ring, notify and show the "New sighting" bar.

Outside the hours the camera keeps watching and sightings are still saved (in To check);
they are only quiet. The server decides with this computer's clock, once, when a sighting
is first made, and saves the result with it.

A range that goes past midnight (22:00 to 06:00) belongs to the day it starts: with only
Friday chosen, Friday 23:00 and Saturday 03:00 are inside, Friday 03:00 is not. The start
time is inside the range, the end time is not.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


@dataclass(frozen=True)
class AlertHours:
    days: tuple[int, ...]  # 0 = Monday … 6 = Sunday, sorted, no repeats
    start: str  # "HH:MM", 24-hour
    end: str

    def to_json(self) -> str:
        return json.dumps({"days": list(self.days), "start": self.start, "end": self.end})

    def as_dict(self) -> dict:
        return {"days": list(self.days), "start": self.start, "end": self.end}

    def words(self) -> str:
        """For the activity log: "Mon, Tue 22:00–06:00"."""
        days = ", ".join(DAY_NAMES[d][:3] for d in self.days)
        return f"{days} {self.start}–{self.end}"


def parse_hours(raw: object) -> AlertHours | None:
    """Check hours sent by the app. None (or "always") means always. Plain-words ValueError."""
    if raw is None or raw == "always":
        return None
    if not isinstance(raw, dict):
        raise ValueError("Choose “Always” or days with a start and end time.")
    days = raw.get("days")
    if not isinstance(days, list) or not days:
        raise ValueError("Choose at least one day.")
    if any(not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6 for d in days):
        raise ValueError("Those days aren’t valid.")
    start, end = raw.get("start"), raw.get("end")
    for value in (start, end):
        if not isinstance(value, str) or not _TIME.fullmatch(value):
            raise ValueError("Give the times as hours and minutes, for example 08:00.")
    if start == end:
        raise ValueError(
            "The start and end times are the same. Choose different times, or “Always”."
        )
    return AlertHours(tuple(sorted(set(days))), start, end)


def load_hours(stored: str | None) -> AlertHours | None:
    """From the database column (NULL: always)."""
    return parse_hours(json.loads(stored)) if stored else None


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def within(hours: AlertHours | None, when: datetime) -> bool:
    """Whether a sighting made at `when` (this computer's local time) is inside the hours."""
    if hours is None:
        return True
    t = when.hour * 60 + when.minute
    start, end = _minutes(hours.start), _minutes(hours.end)
    day = when.weekday()
    if start < end:
        return day in hours.days and start <= t < end
    # Past midnight: the evening part belongs to today, the early part to yesterday's range.
    if t >= start:
        return day in hours.days
    return t < end and (day - 1) % 7 in hours.days


def outside_hours(hours: AlertHours | None, raised_at: str) -> bool:
    """For a sighting first made at `raised_at` (ISO, local time): should it stay quiet?"""
    return not within(hours, datetime.fromisoformat(raised_at))
