"""Which days the user works, what each rules out, and counting them.

A day is its weekday's row, changed by the calendar's rows for that date. Dates are the
calendar's own: that a late night counts toward the day before is only for the log, the plan
and the wrap.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from worklog import clock
from worklog.config import WEEKDAYS, Config, last_day, part_of_day

LIMITS = ("works", "cards", "releases", "risky_releases")
# Days to look through, about 10 years. Without a limit, a week with no working days in it
# would be searched forever.
MOST_DAYS = 3660
ONE = timedelta(days=1)


class DatesError(Exception):
    """There's no answer; the message says why, for the user."""


@dataclass(frozen=True)
class Day:
    date: date
    hours: list[tuple[datetime, datetime]]  # more than one when they're away in between
    dates: list[str]  # the calendar's rows for it
    works: bool
    cards: bool
    releases: bool
    risky_releases: bool


def on(config: Config, day: date) -> Day:
    week = config.tables["weekdays"][WEEKDAYS[day.weekday()]]
    day_starts = config.settings["day_starts"].value
    starts = clock.at(day, week["starts"], day_starts)
    ends = clock.end_at(day, week["ends"], day_starts)
    if starts > ends:  # `day_starts` is after work starts, which the user is told
        starts -= ONE
    hours = [(starts, ends)]
    allowed = dict.fromkeys(LIMITS, True)
    allowed["works"] = week["on"]
    found = []
    kinds = config.rows("day-kinds")
    for row_id, row in config.rows("calendar").items():
        if row["kind"] not in kinds or not row["start_date"] <= day <= last_day(row):
            continue
        found.append(row_id)
        if part_of_day(row):
            away = clock.at(day, row["start_time"], day_starts) if "start_time" in row else starts
            back = clock.end_at(day, row["end_time"], day_starts) if "end_time" in row else ends
            hours = [
                part
                for start, end in hours
                for part in ((start, min(end, away)), (max(start, back), end))
                if part[0] < part[1]
            ]
            allowed["works"] &= bool(hours)
        else:
            for limit in LIMITS:
                allowed[limit] &= kinds[row["kind"]].get(limit, True)
    allowed["risky_releases"] &= allowed["releases"]
    if not allowed["works"]:
        return Day(day, [], found, *[False] * len(LIMITS))
    return Day(day, hours, found, **allowed)


def add(config: Config, start: date, count: int, limit: str = "works") -> list[Day]:
    """The days from the one after `start` to the `count`th that counts, or going back when
    it's below zero."""
    if not count:
        raise DatesError("the number of days can't be 0")
    passed: list[Day] = []
    left = abs(count)
    while left:
        passed.append(step(config, start, (len(passed) + 1) * (1 if count > 0 else -1)))
        left -= getattr(passed[-1], limit)
    return passed


def through(config: Config, start: date, end: date) -> list[Day]:
    """The days after `start`, through `end`: the notice a change on `start` gives."""
    if end < start:
        raise DatesError(f"{end} is before {start}")
    if (end - start).days > MOST_DAYS:
        raise DatesError(f"{start} and {end} are more than 10 years apart")
    return [step(config, start, n) for n in range(1, (end - start).days + 1)]


def release(config: Config, start: date, limit: str = "releases") -> list[Day]:
    """The days from `start` to the first one something can be released on."""
    passed = [step(config, start, 0)]
    while not getattr(passed[-1], limit):
        passed.append(step(config, start, len(passed)))
    return passed


def step(config: Config, start: date, count: int) -> Day:
    if abs(count) > MOST_DAYS:
        raise DatesError(f"there's no such day within 10 years of {start}")
    try:
        return on(config, start + count * ONE)
    except (OverflowError, ValueError):  # past the year 9999; which one depends on the Python
        raise DatesError(f"there's no such day after {start}, or before it") from None


def left_out(config: Config, passed: list[Day], limit: str) -> dict[str, list[date]]:
    """The calendar's rows that ruled days out, and which. A weekend needs no reason."""
    found: dict[str, list[date]] = {}
    for day in passed:
        if not config.tables["weekdays"][WEEKDAYS[day.date.weekday()]]["on"]:
            continue
        limits = {"works", limit, *(["releases"] if limit == "risky_releases" else [])}
        whole, parts = [], []
        for row_id in day.dates:
            row = config.tables["calendar"][row_id]
            kind = config.tables["day-kinds"][row["kind"]]
            if part_of_day(row):
                parts.append(row_id)
            elif not all(kind.get(name, True) for name in limits):
                whole.append(row_id)
        # Hours off are why only when nothing else is, and they left none to work.
        for row_id in whole or ([] if day.works else parts):
            found.setdefault(row_id, []).append(day.date)
    return found


def last_holiday(config: Config) -> date | None:
    """Past it, holidays may be missing from the calendar."""
    rows = [row for row in config.rows("calendar").values() if row["kind"] == "holiday"]
    return max((last_day(row) for row in rows), default=None)
