"""What happened to a card, a follow-up or a record: events, one to a line, and only ever added to.

Each has a `number`, the `time` it was recorded and `on`, the day it happened, which can be
earlier. A wrong one is taken back by an `undo` that names its number, and both stay in the
file. Each store says which fields its events have, and what each event does.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from worklog import files

FARTHEST = timedelta(days=5 * 366)  # a date further off than this is a typo


class EventError(ValueError):
    """It can't be recorded; the message says why."""


@dataclass(frozen=True)
class Event:
    number: int
    time: datetime
    what: str
    on: date
    about: dict[str, Any]

    @property
    def why(self) -> str:
        return self.about.get("why", "")


@dataclass(frozen=True)
class Fields:
    """Each event's own fields, the ones it has to have first. Any event can have a `why`."""

    required: dict[str, dict[str, type]]
    optional: dict[str, dict[str, type]]
    needs: dict[str, str]  # how a missing one is asked for
    clearable: dict[str, set[str]] = field(default_factory=dict)  # by event: None clears them

    def of(self, what: str) -> dict[str, type]:
        return {**self.required[what], **self.optional.get(what, {}), "why": str}

    def about_in(self, row: dict[str, Any]) -> dict[str, Any]:
        """A saved event's fields. One that this version doesn't know is left out, so a later
        version can add some."""
        kinds = self.of(row["what"])
        return {
            name: date.fromisoformat(value) if kinds[name] is date and value is not None else value
            for name, value in row.items()
            if name in kinds
        }

    def check(self, what: str, about: dict[str, Any]) -> None:
        """Raise unless the event has the fields it needs, and they're what they should be."""
        kinds = self.of(what)
        for name in self.required[what]:
            if about.get(name) in (None, ""):
                raise EventError(f"`{what}` needs {self.needs.get(name, f'its {name}')}")
        for name, value in about.items():
            if name not in kinds:
                raise EventError(f"`{what}` has no {name}")
            if value is None and name in self.clearable.get(what, ()):
                continue
            if kinds[name] is float:
                if not hours(value):
                    raise EventError(f"{name} has to be hours, such as 6 or 2.5")
            elif type(value) is not kinds[name]:
                raise EventError(f"{name} can't be {value!r}")
            elif kinds[name] is str:
                check_text(name, value)


def row_of(event: Event) -> dict[str, Any]:
    row = {"time": event.time.isoformat(timespec="seconds"), "number": event.number}
    row |= {"what": event.what, "on": event.on.isoformat()}
    return row | {
        name: value.isoformat() if isinstance(value, date) else value
        for name, value in event.about.items()
    }


def events_by_id(
    path: Path, problems: list[str], fields: Fields, check: Callable[[str, dict[str, Any]], None]
) -> dict[int, list[Event]]:
    """The events in a file that holds many things, each with its number as `id`."""
    found: dict[int, list[Event]] = {}
    for row in files.read_lines(path, problems, times=("time",)):
        try:
            number, event = row["id"], event_in(row, fields, check)
            if type(number) is not int:
                raise TypeError
            found.setdefault(number, []).append(event)
        except (EventError, KeyError, TypeError, ValueError):
            problems.append(f"couldn't read the event at {row.get('time')} in {path}")
    return found


def event_in(
    row: dict[str, Any], fields: Fields, check: Callable[[str, dict[str, Any]], None]
) -> Event:
    """A saved event. Raises when a field is missing or isn't what it should be."""
    what = row["what"]
    if type(row["number"]) is not int or what not in fields.required:
        raise TypeError
    about = fields.about_in(row)
    check(what, about)
    return Event(row["number"], row["time"], what, date.fromisoformat(row["on"]), about)


def check_text(name: str, value: Any) -> None:
    """Raise unless it's a line of text that can be printed: one that can't would break every
    command that shows it, and the history always will."""
    if type(value) is not str or not value.strip():
        raise EventError(f"{name} can't be empty")
    if value.splitlines() != [value]:
        raise EventError(f"{name} has to be one line")
    if any(unicodedata.category(character) == "Cc" for character in value):
        raise EventError(f"{name} has control characters")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise EventError(f"{name} has characters that aren't text") from None


def check_dates(today: date, dates: Iterable[date], past: Iterable[date | None]) -> None:
    """Raise when one is likely a typo, or one of `past`, for what has happened, is still to
    come."""
    for day in dates:
        if abs(day - today) > FARTHEST:
            raise EventError(f"{day} is more than 5 years from now")
    for day in filter(None, past):
        if day > today:
            raise EventError(f"{day} hasn't come yet")


def hours(value: Any) -> bool:
    return type(value) in (int, float) and 0 <= value <= 10_000  # and so not nan


def undone_in(events: list[Event]) -> set[int]:
    """The numbers of the events taken back."""
    undone: set[int] = set()
    known: dict[int, Event] = {}
    for event in events:
        if event.what == "undo":
            target = event.about["event"]
            if target not in known:
                raise EventError(f"there's no event {target} to undo")
            if known[target].what == "undo":
                raise EventError(f"event {target} is an undo; record what it took back again")
            if target in undone:
                raise EventError(f"event {target} is already undone")
            undone.add(target)
        if event.number in known:
            raise EventError(f"there are two events numbered {event.number}")
        known[event.number] = event
    return undone
