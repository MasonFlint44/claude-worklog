"""The time, and which workday it belongs to: work after midnight belongs to the day before,
until the `day_starts` setting."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta


def now() -> datetime:
    """To the second, with the offset, so it stays right when the user travels."""
    return datetime.now().astimezone().replace(microsecond=0)


def workday(moment: datetime, day_starts: str) -> date:
    early = moment.time() < time.fromisoformat(day_starts)
    return moment.date() - timedelta(days=early)


def at(day: date, clock: str, day_starts: str) -> datetime:
    """That time of day on that workday: 01:00 is after midnight, on the next date."""
    moment = time.fromisoformat(clock)
    after_midnight = moment < time.fromisoformat(day_starts)
    return datetime.combine(day + timedelta(days=after_midnight), moment).astimezone()
