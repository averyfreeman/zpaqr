"""Schedule parsing and due-time logic."""

from __future__ import annotations

from datetime import datetime

import pytest

from zpaqr.errors import ConfigError
from zpaqr.schedule import is_due, parse_schedule


def test_parse_daily() -> None:
    schedule = parse_schedule("daily 03:30")
    assert schedule.kind == "daily"
    assert (schedule.hour, schedule.minute) == (3, 30)


def test_parse_every_hours_and_minutes() -> None:
    assert parse_schedule("every 6h").interval_minutes == 360
    assert parse_schedule("every 90m").interval_minutes == 90


def test_parse_weekly() -> None:
    schedule = parse_schedule("weekly sun 04:00")
    assert schedule.kind == "weekly"
    assert schedule.weekday == 6


def test_parse_invalid() -> None:
    with pytest.raises(ConfigError):
        parse_schedule("sometimes")
    with pytest.raises(ConfigError):
        parse_schedule("daily 99:99")


def test_first_run_is_due() -> None:
    assert is_due(parse_schedule("daily 03:30"), now=datetime(2026, 12, 19, 4), last_run=None)


def test_daily_due_after_scheduled_time() -> None:
    schedule = parse_schedule("daily 03:30")
    now = datetime(2026, 12, 19, 4, 0)
    assert is_due(schedule, now=now, last_run=datetime(2026, 12, 18, 3, 30)) is True
    assert is_due(schedule, now=now, last_run=datetime(2026, 12, 19, 3, 30)) is False


def test_daily_not_due_before_time() -> None:
    schedule = parse_schedule("daily 03:30")
    now = datetime(2026, 12, 19, 3, 0)
    assert is_due(schedule, now=now, last_run=datetime(2026, 12, 18, 3, 30)) is False


def test_every_interval() -> None:
    schedule = parse_schedule("every 6h")
    now = datetime(2026, 12, 19, 12, 0)
    assert is_due(schedule, now=now, last_run=datetime(2026, 12, 19, 5, 0)) is True
    assert is_due(schedule, now=now, last_run=datetime(2026, 12, 19, 8, 0)) is False


def test_weekly_only_on_weekday() -> None:
    schedule = parse_schedule("weekly sun 04:00")
    last = datetime(2026, 12, 13, 5)
    sunday = datetime(2026, 12, 20, 5, 0)
    saturday = datetime(2026, 12, 19, 5, 0)  # 2026-12-19 is a Saturday
    assert is_due(schedule, now=sunday, last_run=last) is True
    assert is_due(schedule, now=saturday, last_run=last) is False
