"""Follow-ups: waits, which someone else owes the user, and action items, which the user does by
a date. What happened to them is one line per event, only ever added to, all in one file:

    follow-ups/follow-ups.jsonl    {"time": …, "id": 7, "number": 2, "what": "nudged",
                                    "on": "2027-01-14"}

`id` is the follow-up's and `number` the event's within it (see events.py). Where one stands is
worked out from its events. When a wait is due a nudge depends on the calendar and the wait
types too, so that's worked out when it's asked for; a repeating item's next date is saved, so
a later change to the calendar doesn't move it.
"""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from worklog import clock, data, days, files
from worklog.config import Config
from worklog.events import (
    FARTHEST,
    Event,
    EventError,
    Fields,
    check_dates,
    row_of,
    undone_in,
)

FILE = "follow-ups.jsonl"
WAIT, ACTION = "wait", "action"  # the kinds, and the event that adds each
PULL_REQUEST = re.compile(r"[\w.-]+/[\w.-]+#[1-9]\d{0,8}")
REPEATS = re.compile(r"(?:([1-9]\d?) )?(week|month|year)|(first|last) working day")

REQUIRED: dict[str, dict[str, type]] = {
    WAIT: {"who": str, "text": str, "type": str},
    ACTION: {"text": str, "date": date},
    "edit": {},
    # to a wait
    "asked": {},
    "nudged": {},
    "by": {},
    "close": {"outcome": str},
    # to an action item
    "move": {"date": date, "why": str},
    "done": {},
    "skip": {"why": str},
    "drop": {"why": str},
    "undo": {"event": int, "why": str},
}
OPTIONAL: dict[str, dict[str, type]] = {
    # `ask_by`: it hasn't been asked yet. `by`: when to nudge, instead of the type's number.
    WAIT: {"ask_by": date, "by": date, "card": str, "pr": str, "where": str, "then": str},
    ACTION: {"card": str, "repeat": str},
    "edit": {
        "who": str,
        "text": str,
        "type": str,
        "card": str,
        "pr": str,
        "where": str,
        "then": str,
        "repeat": str,
    },
    "asked": {"by": date, "where": str},
    "nudged": {"by": date},
    "by": {"date": date},  # without one, the type's number counts again
    "done": {"next": date},
    "skip": {"next": date},
}
NEEDS = {"why": "a reason", "outcome": "what came of it", "text": "what it's for"}
CLEARS = {"card", "pr", "where", "then", "repeat"}
DATED = {"move", "done", "skip"}  # they change an action item's date
FIELDS = Fields(REQUIRED, OPTIONAL, NEEDS, {"edit": CLEARS})


@dataclass(frozen=True)
class Move:
    on: date
    old: date
    new: date
    why: str


@dataclass
class FollowUp:
    id: int
    events: list[Event]  # as recorded, with the ones taken back
    undone: set[int]
    kind: str = ""
    text: str = ""
    card: str = ""
    closed: date | None = None
    outcome: str = ""
    dropped: bool = False
    # A wait's
    who: str = ""
    type: str = ""
    pr: str = ""  # owner/repo#12
    where: str = ""  # it was asked
    then: str = ""  # what to do with the answer
    asked: date | None = None
    ask_by: date | None = None  # while it hasn't been asked
    nudges: list[date] = field(default_factory=list)
    by: date | None = None  # set by hand
    # An action item's
    when: date | None = None
    planned: date | None = None  # its date before any moves, which its pattern goes on from
    repeat: str = ""
    since: date | None = None  # where the pattern began
    moves: list[Move] = field(default_factory=list)  # of this date
    done: list[date] = field(default_factory=list)  # each time, when it repeats
    skipped: list[date] = field(default_factory=list)


def read_all(root: Path, problems: list[str]) -> list[FollowUp]:
    path = data.folder(root, "follow-ups") / FILE
    unread: list[str] = []
    found = []
    for number, events in events_in(path, unread).items():
        try:
            found.append(replay(number, events))
        except EventError as error:
            if not unread:  # or that's why
                problems.append(f"{path}: {number}: {error}")
    problems += unread
    return [item for item in found if item]


def events_in(path: Path, problems: list[str]) -> dict[int, list[Event]]:
    """Every follow-up's events, by its id."""
    found: dict[int, list[Event]] = {}
    for row in files.read_lines(path, problems, times=("time",)):
        try:
            number, event = event_in(row)
            found.setdefault(number, []).append(event)
        except (EventError, KeyError, TypeError, ValueError):
            problems.append(f"couldn't read the event at {row.get('time')} in {path}")
    return found


def event_in(row: dict[str, Any]) -> tuple[int, Event]:
    """A saved event, and which follow-up it's for. Raises when a field is missing or isn't
    what it should be."""
    what = row["what"]
    if type(row["id"]) is not int or type(row["number"]) is not int or what not in REQUIRED:
        raise TypeError
    about = FIELDS.about_in(row)
    check(what, about)
    return row["id"], Event(row["number"], row["time"], what, date.fromisoformat(row["on"]), about)


def check(what: str, about: dict[str, Any]) -> None:
    FIELDS.check(what, about)
    if about.get("pr") and not PULL_REQUEST.fullmatch(about["pr"]):
        raise EventError(f"{about['pr']!r} isn't a pull request, such as owner/repo#12")
    if about.get("repeat"):
        length(about["repeat"])


def length(repeat: str) -> tuple[int, str]:
    """How many of which: (2, "week"), or (1, "first") for the first working day of a month."""
    match = REPEATS.fullmatch(repeat)
    if not match:
        raise EventError(
            f"{repeat!r} isn't how often it repeats: week, month or year, with a number for"
            " more than one (2 weeks), or first working day or last working day, of each month"
        )
    count, unit = int(match[1] or 1), match[2] or match[3]
    if count * {"month": 52 / 12, "year": 52}.get(unit, 1) > 5 * 52:
        raise EventError("it can't be more than 5 years between")
    return count, unit


def record(
    root: Path,
    config: Config,
    number: int | None,
    what: str,
    on: date,
    now: datetime | None = None,
    **about: Any,
) -> FollowUp | None:
    """Record what happened to follow-up `number` on that day, or add one when it's None, and
    give it as it then stands: None once an `undo` has taken back what added it."""
    now = now or clock.now()
    check(what, about)
    dates = [on, *(value for value in about.values() if isinstance(value, date))]
    check_dates(now.date(), dates, [on])
    with data.locked(root):
        problems: list[str] = []
        path = data.folder(root, "follow-ups") / FILE
        there = events_in(path, problems)
        if problems:  # what's missing could be what this doesn't fit, or have the next number
            raise EventError("; ".join(problems))
        if number is None:
            number = max(there, default=0) + 1
        elif number not in there:
            raise EventError(f"there's no follow-up {number}")
        events = there.get(number, [])
        before = standing(number, events)
        if about.get("type") and about["type"] not in config.rows("wait-types"):
            types = ", ".join(config.rows("wait-types"))
            raise EventError(f"there's no type of wait called {about['type']}, only {types}")
        if before:
            check_order(before, what, on, about)
        if before and before.repeat and what in ("done", "skip"):
            about["next"] = next_date(config, before, on)
        event = Event(max((e.number for e in events), default=0) + 1, now, what, on, about)
        after = replay(number, [*events, event])
        if after and what != "undo":
            check_nudge(config, before, after, event)
        files.append_lines(path, [{"id": number, **row_of(event)}])
        return after


def standing(number: int, events: list[Event]) -> FollowUp | None:
    """Where it stands, or None when that can't be worked out: an `undo` may repair it."""
    try:
        return replay(number, events)
    except EventError:
        return None


def check_order(item: FollowUp, what: str, on: date, about: dict[str, Any]) -> None:
    """Raise when something later has a date that follows from what this would change, once the
    item has had a pattern. Left in the wrong round, it could hide one that's due."""
    standing = [event for event in item.events if event.number not in item.undone]
    if not (about.get("repeat") or any(event.about.get("repeat") for event in standing)):
        return
    dated = [event for event in standing if event.what in DATED or "repeat" in event.about]
    if what == "undo":
        changed = [event for event in dated if event.number == about["event"]]
        if not changed:
            return
        after = (changed[0].on, changed[0].number)
    elif what in DATED or "repeat" in about:
        after = (on, item.events[-1].number)
    else:
        return
    for event in dated:
        if event.what != ACTION and (event.on, event.number) > after:
            raise EventError(
                f"event {event.number} ({event.what}, {event.on}) came after that, and its date"
                " follows from it; undo that first"
            )
    again = what == "done" and not about.get("why") and on in [*item.done, *item.skipped]
    if again and item.repeat and item.when > on:
        raise EventError(
            f"{item.id} was already done or skipped on {on}, and is next for {item.when}; if that"
            " one is done too, say so with a reason"
        )


def check_nudge(config: Config, before: FollowUp | None, after: FollowUp, event: Event) -> None:
    """Raise when a wait would be left with no date to nudge by, or with one put off for no
    reason, since a list of what's due could be cleared that way."""
    if after.kind != WAIT or after.closed:
        return
    new = due(config, after)
    if new is None:
        raise EventError(
            f"the type {after.type} doesn't say when to nudge, so give the date"
            + (" with --by" if event.what in (WAIT, "asked", "nudged") else ", with `wait by`")
        )
    usual = due(config, before) if before and event.what in ("by", "edit") else None
    if not usual and after.by and (event.what != "nudged" or "by" in event.about):
        usual = counted(config, after)
    if usual and new > usual and not event.why:
        raise EventError(f"{new} is later than {usual}, when it would be due; that needs a reason")


def due(config: Config, item: FollowUp) -> date | None:
    """The day it needs the user, or None when it's closed or a wait's can't be worked out."""
    if item.closed:
        return None
    if item.kind == ACTION:
        return item.when
    return item.ask_by or item.by or counted(config, item)


def counted(config: Config, item: FollowUp) -> date | None:
    """When to nudge, by the wait's type: its working days after the last ask or nudge."""
    row = config.rows("wait-types").get(item.type, {})
    count = row.get("first_nudge")
    if item.nudges:
        count = row.get("later_nudges", count)
    if count is None or item.asked is None:
        return None
    try:
        return days.add(config, max([item.asked, *item.nudges]), count)[-1].date
    except days.DatesError:  # no more working days
        return None


def next_date(config: Config, item: FollowUp, on: date) -> date:
    """The first date in its pattern after the one it had, and after the day it was done."""
    count, unit = length(item.repeat)
    after = max(item.planned, on)
    if unit == "week":
        gap = 7 * count
        return item.since + timedelta(days=((after - item.since).days // gap + 1) * gap)
    if unit in ("first", "last"):
        month = item.planned.replace(day=1)
        if item.planned != item.since:  # it was this month's, even if the calendar has changed
            month = in_months(month, 1)
        while month < after + FARTHEST:
            found = working_day(config, month, unit)
            if found and found > after:
                return found
            month = in_months(month, 1)
        raise EventError("no month in the next 5 years has a working day")
    months = count * (12 if unit == "year" else 1)
    passed = (after.year - item.since.year) * 12 + after.month - item.since.month
    times = passed // months
    found = in_months(item.since, times * months)
    return found if found > after else in_months(item.since, (times + 1) * months)


def working_day(config: Config, month: date, which: str) -> date | None:
    """The first or last working day of the month that date is in."""
    end = monthrange(month.year, month.month)[1]
    order = range(1, end + 1) if which == "first" else range(end, 0, -1)
    for number in order:
        day = month.replace(day=number)
        if days.step(config, day, 0).works:
            return day
    return None


def in_months(day: date, count: int) -> date:
    """The same day that many months later, or the month's last when it's shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 + count, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def replay(number: int, events: list[Event]) -> FollowUp | None:
    """The follow-up after its events, in the order they happened. Raises when one doesn't
    fit."""
    undone = undone_in(events)
    kept = [event for event in events if event.number not in undone and event.what != "undo"]
    if not kept:
        return None
    newest = events[-1]
    kept.sort(key=lambda event: (event.what not in (WAIT, ACTION), event.on, event.number))
    if kept[0].what not in (WAIT, ACTION):
        if newest.what == "undo":
            raise EventError("that added it, so undo everything else first")
        raise EventError("what added it is missing")
    item = FollowUp(number, events, undone, kind=kept[0].what)
    for event in kept:
        try:
            apply(item, event)
        except EventError as error:
            if event is newest:
                raise
            raise EventError(
                f"that doesn't fit event {event.number} ({event.what}, {event.on}): {error}"
            ) from None
    return item


# ---- what each event does ----


def apply(item: FollowUp, event: Event) -> None:
    kinds, does = APPLY[event.what]
    if item.kind not in kinds:
        raise EventError(f"{item.id} is {a_kind(item)}; use `worklog {item.kind}`")
    if item.text and event.what in (WAIT, ACTION):
        raise EventError(f"{item.id} was already added")
    if item.closed:
        how = "dropped" if item.dropped else "closed" if item.kind == WAIT else "done"
        raise EventError(f"{item.id} was {how} on {item.closed}; undo that, or add a new one")
    does(item, event)


def add(item: FollowUp, event: Event) -> None:
    about = event.about
    for name in ("text", "card", "who", "type", "pr", "where", "then", "repeat"):
        setattr(item, name, about.get(name, ""))
    if item.kind == ACTION:
        not_before(about["date"], event)
        item.when = item.planned = item.since = about["date"]
    elif "ask_by" in about:
        if "by" in about:
            raise EventError("the day to nudge can be set once it's been asked")
        not_before(about["ask_by"], event)
        item.ask_by = about["ask_by"]
    else:
        asked(item, event)


def edit(item: FollowUp, event: Event) -> None:
    changes = {name: value for name, value in event.about.items() if name != "why"}
    if not changes:
        raise EventError("`edit` needs something to change")
    for name in changes:
        if name not in FIELDS.of(item.kind):
            raise EventError(f"{item.id} has no {name}, being {a_kind(item)}")
        setattr(item, name, changes[name] or "")
    if "repeat" in changes:  # from its date as it is now
        item.since = item.planned = item.when


def a_kind(item: FollowUp) -> str:
    return "a wait" if item.kind == WAIT else "an action item"


def first_asked(item: FollowUp, event: Event) -> None:
    if item.asked:
        raise EventError(f"{item.id} was asked on {item.asked}; another ask is a nudge")
    asked(item, event)
    item.where = event.about.get("where", item.where)


def asked(item: FollowUp, event: Event) -> None:
    item.asked, item.ask_by = event.on, None
    set_by(item, event)


def nudged(item: FollowUp, event: Event) -> None:
    if not item.asked:
        raise EventError(f"{item.id} hasn't been asked yet; record `asked` first")
    after_asking(item, event)
    item.nudges.append(event.on)
    set_by(item, event)


def after_asking(item: FollowUp, event: Event) -> None:
    if item.asked and event.on < item.asked:
        raise EventError(f"{item.id} wasn't asked until {item.asked}")


def set_by(item: FollowUp, event: Event) -> None:
    item.by = event.about.get("by")
    if item.by:
        not_before(item.by, event)


def nudge_by(item: FollowUp, event: Event) -> None:
    new = event.about.get("date")
    if new:
        not_before(new, event)
    if item.ask_by:
        if not new:
            raise EventError(f"{item.id} hasn't been asked yet, so it needs a date to ask by")
        item.ask_by = new
    else:
        item.by = new


def close(item: FollowUp, event: Event) -> None:
    after_asking(item, event)
    item.closed, item.outcome = event.on, event.about["outcome"]


def move(item: FollowUp, event: Event) -> None:
    new = event.about["date"]
    not_before(new, event)
    if new == item.when:
        raise EventError(f"{item.id} is already for {new}")
    item.moves.append(Move(event.on, item.when, new, event.why))
    item.when = new


def done(item: FollowUp, event: Event) -> None:
    item.done.append(event.on)
    go_on(item, event)


def skip(item: FollowUp, event: Event) -> None:
    if not item.repeat:
        raise EventError(f"{item.id} doesn't repeat, so it's dropped rather than skipped")
    item.skipped.append(event.on)
    go_on(item, event)


def go_on(item: FollowUp, event: Event) -> None:
    """Close it, or give it its next date when it repeats."""
    if not item.repeat:
        item.closed = event.on
        return
    if "next" not in event.about:
        raise EventError(f"{item.id} repeats, and its next date is missing")
    item.when = item.planned = event.about["next"]
    item.moves = []


def drop(item: FollowUp, event: Event) -> None:
    item.closed, item.dropped, item.outcome = event.on, True, event.why


def not_before(day: date, event: Event) -> None:
    if day < event.on:
        raise EventError(f"{day} is before {event.on}, the day it was set")


APPLY = {
    WAIT: ({WAIT}, add),
    ACTION: ({ACTION}, add),
    "edit": ({WAIT, ACTION}, edit),
    "asked": ({WAIT}, first_asked),
    "nudged": ({WAIT}, nudged),
    "by": ({WAIT}, nudge_by),
    "close": ({WAIT}, close),
    "move": ({ACTION}, move),
    "done": ({ACTION}, done),
    "skip": ({ACTION}, skip),
    "drop": ({ACTION}, drop),
}
