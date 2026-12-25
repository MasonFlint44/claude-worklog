"""What `worklog dates` answers. Claude repeats it to people, so it says what an answer left
out and what it may be missing."""

from __future__ import annotations

from datetime import date

from worklog import clock, days
from worklog.config import Config
from worklog.days import DatesError, Day

OPTIONS = {"add": {"--cards"}, "count": {"--cards"}, "release": {"--risky"}}


def answer(config: Config, args: list[str]) -> list[str] | None:
    """The lines to print, or None when that's not how the command is used."""
    options = {arg for arg in args if arg.startswith("--")}
    command, *given = [arg for arg in args if arg not in options] or ["on"]
    if options - OPTIONS.get(command, set()):
        return None
    limit, kind = "works", "working days"
    if "--cards" in options:
        limit, kind = "cards", "days with card work"

    match command, given:
        case "on", [] | [_]:
            day = days.step(config, a_date(*given), 0)
            return [*about(config, day), *missing(config, [day])]
        case "add", [start, count]:
            first, number = a_date(start), a_number(count)
            passed = days.add(config, first, number, limit)
            way = "before" if number < 0 else "after"
            lines = [f"{shown(passed[-1].date)} ({kind} {way} {shown(first)}: {abs(number)})"]
        case "count", [start, end]:
            first, last = a_date(start), a_date(end)
            passed = days.through(config, first, last)
            number = sum(getattr(day, limit) for day in passed)
            lines = [f"{number} ({kind} after {shown(first)}, through {shown(last)})"]
        case "release", [] | [_]:
            limit = "risky_releases" if "--risky" in options else "releases"
            passed = days.release(config, a_date(*given), limit)
            lines = [f"{shown(passed[-1].date)} (the first day to release on)"]
        case _:
            return None

    for row_id, out in days.left_out(config, passed, limit).items():
        ends = sorted({min(out), max(out)})
        lines.append(f"- left out: {row_id}, {' to '.join(shown(day) for day in ends)}")
    if command == "release" and not passed[-1].risky_releases:
        lines.append("Only low-risk changes can go out then; `--risky` is for the rest.")
    return [*lines, *missing(config, passed)]


def about(config: Config, day: Day) -> list[str]:
    first = f"{shown(day.date)}: not a working day."
    if day.works:
        hours = " and ".join(f"{start:%H:%M}–{end:%H:%M}" for start, end in day.hours)
        lunch = [config.settings[name].value for name in ("lunch_starts", "lunch_ends")]
        at = clock.at(day.date, lunch[0], config.settings["day_starts"].value)
        if any(start <= at < end for start, end in day.hours):
            hours += f", lunch {'–'.join(lunch)}"
        first = f"{shown(day.date)}: a working day, {hours}."
        first += " No card work." * (not day.cards)
        if not day.risky_releases:
            first += " Only low-risk releases." if day.releases else " No releases."
    lines = [first]
    for row_id in day.dates:
        row = config.tables["calendar"][row_id]
        times = f", from {row['start_time']}" if "start_time" in row else ""
        times += f", until {row['end_time']}" if "end_time" in row else ""
        text = config.tables["day-kinds"][row["kind"]]["text"]
        lines.append(f"- {row_id} ({row['kind']}{times}): {text}")
    return lines


def missing(config: Config, passed: list[Day]) -> list[str]:
    """What the answer may not know about."""
    lines = []
    if config.missing_addons:
        off = ", ".join(name for name, folder in config.addons.items() if not folder)
        off = off or "unknown"
        lines.append(f"Any dates from add-ons that aren't on here weren't counted: {off}.")
        tables = ("calendar.toml: ", "day-kinds.toml: ")
        lines += [f"- {line}" for line in config.waiting if any(name in line for name in tables)]
    return lines + holidays(config, passed)


def holidays(config: Config, passed: list[Day]) -> list[str]:
    """Whether the calendar may be missing holidays for those days."""
    last = days.last_holiday(config)
    if last is None:
        return ["There are no holidays in the calendar, so none were taken into account."]
    if any(day.date > last for day in passed):
        return [f"The calendar's last holiday is {shown(last)}; later ones may be missing."]
    return []


def a_date(text: str | None = None) -> date:
    """A date on the calendar; today, when none was given."""
    if text is None:
        return clock.now().date()
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise DatesError(f"{text!r} isn't a date, such as 2027-01-31") from None


def a_number(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise DatesError(f"{text!r} isn't a number of days") from None


def shown(day: date) -> str:
    return f"{day:%a %Y-%m-%d}"
