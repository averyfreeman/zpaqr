"""Job scheduling: parse schedule strings and decide when a job is due.

Supported forms::

    daily 03:30        once a day at 03:30
    weekly sun 04:00   once a week on the given weekday
    hourly             once an hour
    every 6h / 90m     a fixed interval

``zpaqr run-due`` (invoked periodically, e.g. by launchd or systemd) runs the
jobs whose schedule has come around, using the recorded last run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from .errors import ConfigError

_DAILY_RE = re.compile(r"^daily\s+(\d{1,2}):(\d{2})$")
_WEEKLY_RE = re.compile(r"^weekly\s+(mon|tue|wed|thu|fri|sat|sun)\s+(\d{1,2}):(\d{2})$")
_EVERY_RE = re.compile(r"^every\s+(\d+)\s*(m|min|mins|minutes?|h|hr|hrs|hours?)$")
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


@dataclass(frozen=True, slots=True)
class Schedule:
    kind: str  # daily | weekly | hourly | every
    hour: int = 0
    minute: int = 0
    weekday: int | None = None
    interval_minutes: int | None = None
    raw: str = ""


def _validate_time(hour: int, minute: int, text: str) -> None:
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ConfigError(f"invalid time in schedule {text!r}")


def parse_schedule(text: str) -> Schedule:
    stripped = text.strip().lower()
    if stripped == "hourly":
        return Schedule(kind="hourly", raw=text)
    match = _DAILY_RE.match(stripped)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        _validate_time(hour, minute, text)
        return Schedule(kind="daily", hour=hour, minute=minute, raw=text)
    match = _WEEKLY_RE.match(stripped)
    if match:
        hour, minute = int(match.group(2)), int(match.group(3))
        _validate_time(hour, minute, text)
        return Schedule(
            kind="weekly",
            weekday=_WEEKDAYS[match.group(1)],
            hour=hour,
            minute=minute,
            raw=text,
        )
    match = _EVERY_RE.match(stripped)
    if match:
        amount = int(match.group(1))
        minutes = amount * 60 if match.group(2).startswith("h") else amount
        if minutes <= 0:
            raise ConfigError(f"interval must be positive in schedule {text!r}")
        return Schedule(kind="every", interval_minutes=minutes, raw=text)
    raise ConfigError(
        f"unrecognized schedule {text!r}; try 'daily 03:30', 'hourly', "
        "'weekly sun 04:00', or 'every 6h'"
    )


def is_due(schedule: Schedule, *, now: datetime, last_run: datetime | None) -> bool:
    if last_run is None:
        return True
    if schedule.kind == "every":
        return now - last_run >= timedelta(minutes=schedule.interval_minutes or 0)
    if schedule.kind == "hourly":
        return now - last_run >= timedelta(hours=1)
    if schedule.kind == "weekly" and now.weekday() != schedule.weekday:
        return False
    target = now.replace(hour=schedule.hour, minute=schedule.minute, second=0, microsecond=0)
    return now >= target and last_run < target
