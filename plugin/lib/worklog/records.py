"""Records: decisions, lessons, the track record and what was said in each 1:1. What happened
to each is one line per event, only ever added to, with a file for each kind:

    records/decisions.jsonl    {"time": …, "id": 7, "number": 2, "what": "end",
                                "on": "2027-01-14", "why": …}

`id` is the record's, within its kind, and `number` the event's within it (see events.py).
Events are read in the order they were recorded, so an edit always corrects what was there.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from worklog import cards, clock, data, files
from worklog.config import Config
from worklog.events import (
    Event,
    EventError,
    Fields,
    check_dates,
    check_text,
    events_by_id,
    row_of,
    undone_in,
)

DECISION, LESSON, TRACK_RECORD, ONE_ON_ONE = "decision", "lesson", "track-record", "one-on-one"
LINK = re.compile(r"https?://\S+")
ENDS = {"until", "until_card", "until_then"}  # a day, a card being closed, or anything else

NEEDS = {
    "why": "a reason",
    "by": "who made it",
    "text": "what it says",
    "lines": "what was said",
}
UNDO: dict[str, type] = {"event": int, "why": str}


def fields(
    required: dict[str, dict[str, type]],
    optional: dict[str, dict[str, type]],
    clearable: set[str] = frozenset(),
) -> Fields:
    clears = dict.fromkeys(("add", "change", "edit"), clearable)
    return Fields({**required, "undo": UNDO}, optional, NEEDS, clears)


ABOUT: dict[str, type] = {"card": str, "link": str}
UNTIL: dict[str, type] = {"until": date, "until_card": str, "until_then": str}
OF_LESSON: dict[str, type] = {
    "general": bool,
    "happened": str,
    "changed": str,
    "share": list,
    **ABOUT,
}
FIELDS = {
    DECISION: fields(
        {
            "add": {"text": str, "by": str},
            "change": {"text": str, "by": str},
            "edit": {},
            "end": {"why": str},
        },
        {
            "add": UNTIL | ABOUT,
            "change": UNTIL | ABOUT,
            "edit": {"text": str, "by": str, "reason": str, **UNTIL, **ABOUT},
        },
        {"card", "link", "until", "reason"},
    ),
    LESSON: fields(
        {"add": {"text": str}, "edit": {}, "shared": {"where": str}},
        {"add": OF_LESSON, "edit": {"text": str, **OF_LESSON}},
        {"happened", "changed", "share", *ABOUT},
    ),
    TRACK_RECORD: fields(
        {"add": {"type": str, "text": str}, "edit": {}},
        {"add": ABOUT, "edit": {"type": str, "text": str, **ABOUT}},
        set(ABOUT),
    ),
    ONE_ON_ONE: fields({"add": {"who": str, "lines": list}, "note": {"lines": list}}, {}),
}
FILES = {
    DECISION: "decisions.jsonl",
    LESSON: "lessons.jsonl",
    TRACK_RECORD: "track-record.jsonl",
    ONE_ON_ONE: "one-on-ones.jsonl",
}
NAMES = {
    DECISION: "decision",
    LESSON: "lesson",
    TRACK_RECORD: "line in the track record",
    ONE_ON_ONE: "1:1",
}


@dataclass(frozen=True)
class Before:
    """What a decision was, until it changed."""

    text: str
    by: str
    on: date  # it changed
    had_end: bool


@dataclass
class Record:
    kind: str
    id: int
    events: list[Event]  # as recorded, with the ones taken back
    undone: set[int]
    on: date  # it happened; for a decision, when the one in force was made
    about: dict[str, Any]  # what it says now
    # A decision's
    why: str = ""
    before: list[Before] = field(default_factory=list)
    ended: tuple[date, str] | None = None  # by hand, or as `end_of` works out
    # A lesson's
    shared: list[tuple[date, str]] = field(default_factory=list)

    @property
    def to_share(self) -> list[str]:
        done = {where.casefold() for _, where in self.shared}
        return [where for where in self.about.get("share", []) if where.casefold() not in done]


def path_of(root: Path, kind: str) -> Path:
    return data.folder(root, "records") / FILES[kind]


def read_all(root: Path, kind: str, problems: list[str]) -> list[Record]:
    """Every record of that kind, a decision with whether it has ended."""
    path = path_of(root, kind)
    unread: list[str] = []
    found = []
    for number, events in events_by_id(path, unread, FIELDS[kind], checker(kind)).items():
        try:
            record = replay(kind, number, events)
        except EventError as error:
            if not unread:  # or that's why
                problems.append(f"{path}: {number}: {error}")
            continue
        if record:
            record.ended = record.ended or end_of(root, record, problems)
            found.append(record)
    problems[:] = dict.fromkeys([*problems, *unread])  # decisions can wait for the same card
    return found


def end_of(root: Path, record: Record, problems: list[str]) -> tuple[date, str] | None:
    """When a decision ended by itself, and why. One whose card can't be read is still in
    force: the problem is said, and dropping it silently would be worse."""
    until, card_id = record.about.get("until"), record.about.get("until_card")
    if until and until < clock.now().date():
        return until, "that was its last day"
    if card_id:
        try:
            card = cards.read(root, card_id, problems)
        except (data.DataError, OSError) as error:  # such as cards being migrated
            problems.append(str(error))
            return None
        if card and card.closed:
            return card.closed, f"{card.id} was closed"
    return None


def checker(kind: str) -> Callable[[str, dict[str, Any]], None]:
    return lambda what, about: check(kind, what, about)


def check(kind: str, what: str, about: dict[str, Any]) -> None:
    FIELDS[kind].check(what, about)
    if about.get("link") and not LINK.fullmatch(about["link"]):
        raise EventError(f"{about['link']!r} isn't a link, such as https://example.com/1")
    for name in ("lines", "share"):
        for line in about.get(name) or []:
            check_text(name, line)
    if "lines" in about and not about["lines"]:
        raise EventError(f"`{what}` needs {NEEDS['lines']}")
    if sum(about.get(name) is not None for name in ENDS) > 1:
        raise EventError("a decision has one end")


def record(
    root: Path,
    config: Config,
    kind: str,
    number: int | None,
    what: str,
    on: date,
    now: datetime | None = None,
    **about: Any,
) -> Record | None:
    """Record what happened to a record on that day, or add one when `number` is None, and
    give it as it then stands: None once an `undo` has taken back what added it."""
    now = now or clock.now()
    check(kind, what, about)
    dates = [on, *(value for value in about.values() if isinstance(value, date))]
    check_dates(now.date(), dates, [on])
    if about.get("type") and about["type"] not in config.rows(TRACK_RECORD):
        types = ", ".join(config.rows(TRACK_RECORD))
        raise EventError(f"the track record has no type {about['type']}, only {types}")
    with data.locked(root):
        problems: list[str] = []
        path = path_of(root, kind)
        there = events_by_id(path, problems, FIELDS[kind], checker(kind))
        if problems:  # what's missing could be what this doesn't fit, or have the next number
            raise EventError("; ".join(problems))
        if number is None:
            if kind == ONE_ON_ONE:
                check_new_one(there, about["who"], on)
            number = max(there, default=0) + 1
        elif number not in there:
            raise EventError(f"there's no {NAMES[kind]} {number}")
        events = there.get(number, [])
        event = Event(max((e.number for e in events), default=0) + 1, now, what, on, about)
        after = replay(kind, number, [*events, event])
        if after:
            if what == "change" and after.before[-1].text == about["text"]:
                raise EventError(f"{number} already says that; `edit` corrects the rest")
            ends = end_of(root, after, problems)
            if problems and about.keys() & ENDS:  # it could be over already
                raise EventError("; ".join(problems))
            over = ends and (ends[0] < after.on or ends[0] == after.on == now.date())
            if over and about.keys() & ENDS:
                raise EventError(
                    f"it would already be over: {ends[1]} on {ends[0]}, and it was decided on"
                    f" {after.on}; give another --until, or leave it out"
                )
            after.ended = after.ended or ends
        files.append_lines(path, [{"id": number, **row_of(event)}])
        return after


def check_new_one(there: dict[int, list[Event]], who: str, on: date) -> None:
    """Raise when that 1:1 is already there: another session may have written it up."""
    for number, events in there.items():
        try:
            one = replay(ONE_ON_ONE, number, events)
        except EventError:  # the list says so
            continue
        if one and one.on == on and one.about["who"].casefold() == who.casefold():
            raise EventError(
                f"1:1 {number} is already the one with {one.about['who']} on {on}; add to it with"
                f" `worklog one-on-one note {number}`"
            )


def replay(kind: str, number: int, events: list[Event]) -> Record | None:
    """The record after its events. Raises when one doesn't fit."""
    undone = undone_in(events)
    kept = [event for event in events if event.number not in undone and event.what != "undo"]
    for event in events:
        if event.what == "undo":
            check_undo(event, events, undone)
    if not kept:
        return None
    first, *rest = kept
    if first.what != "add":
        if any(event.what == "add" for event in events):
            raise EventError(f"adding {number} was undone, so add a new one")
        raise EventError("what added it is missing")
    found = Record(kind, number, events, undone, first.on, given(first), first.why)
    if kind == ONE_ON_ONE:
        found.about["lines"] = list(found.about["lines"])
    check_whole(found)
    for event in rest:
        apply(found, event)
    return found


def check_undo(undo: Event, events: list[Event], undone: set[int]) -> None:
    """Raise when something recorded since would be left without what it was about."""
    target = undo.about["event"]
    before = [event for event in events if event.number < undo.number]
    taken = next((event for event in before if event.number == target), None)
    if not taken:  # only when the file was edited
        raise EventError(f"event {undo.number} undoes a later one")
    later = [
        event
        for event in before
        if event.number > target and event.what != "undo" and event.number not in undone
    ]
    if taken.what == "add" and later:
        raise EventError("that added it, so undo everything else first")
    if taken.what == "change":
        for event in later:
            if event.what == "edit":
                raise EventError(f"event {event.number} corrected that; undo it first")


def given(event: Event) -> dict[str, Any]:
    return {name: value for name, value in event.about.items() if name != "why" and value}


def apply(record: Record, event: Event) -> None:
    if event.what == "add":
        raise EventError(f"{record.id} was already added")
    if record.ended:
        raise EventError(f"{record.id} was ended on {record.ended[0]}; undo that, or add a new one")
    if event.what != "edit" and event.on < record.on:
        raise EventError(f"{event.on} is before {record.on}, the day of {record.id}")
    about = record.about
    match event.what:
        case "change":
            had_end = bool(about.keys() & ENDS)
            record.before.append(Before(about["text"], about["by"], event.on, had_end))
            record.on, record.why = event.on, event.why
            for name in ENDS:  # it was the old one's
                about.pop(name, None)
            update(record, event)
        case "edit":
            if not event.about.keys() - {"why"}:
                raise EventError("`edit` needs something to change")
            if "reason" in event.about:
                record.why = event.about["reason"] or ""
            update(record, event)
        case "end":
            record.ended = event.on, event.why
        case "shared":
            where = event.about["where"]
            if where.casefold() in {there.casefold() for _, there in record.shared}:
                raise EventError(f"{record.id} was already shared in {where}")
            record.shared.append((event.on, where))
        case "note":
            about["lines"] += event.about["lines"]


def update(record: Record, event: Event) -> None:
    """Change what the event gives, and leave the rest. An empty field was cleared."""
    if event.about.keys() & ENDS:  # it has one, so another kind takes its place
        for name in ENDS:
            record.about.pop(name, None)
    for name, value in event.about.items():
        if name not in ("why", "reason"):
            record.about.pop(name, None)
            if value:
                record.about[name] = value
    check_whole(record)


def check_whole(record: Record) -> None:
    """Raise when what it says doesn't fit together."""
    if record.kind == LESSON and not record.about.keys() & {"general", "happened"}:
        raise EventError("a lesson needs what happened, unless it's a general one")
    until = record.about.get("until")
    if until and until < record.on:
        raise EventError(f"it would end on {until}, before {record.on}, when it was decided")
