"""Cards: what happened to each one, one line per event, only ever added to.

    cards/<card>.jsonl    {"time": …, "number": 4, "what": "due", "on": "2027-01-14",
                           "date": "2027-01-19", "why": "Access took three days"}

`time` is when it was recorded and `on` the day it happened, which can be earlier. Where a
card stands is worked out by going through its events by day, so it's never saved. An event
that doesn't fit the others is refused. A wrong one is taken back by an `undo` that names its
number, and both stay in the file.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from worklog import clock, data, files

CARD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")  # it names a file
FARTHEST = timedelta(days=5 * 366)  # a date further off than this is a typo

# Each event's own fields, the ones it has to have first. Any event can have a `why`.
REQUIRED: dict[str, dict[str, type]] = {
    "add": {"title": str},
    "edit": {},
    "start": {},
    "block": {"why": str},
    "pause": {"by": str, "why": str},
    "resume": {},
    "due": {},
    "estimate": {"hours": float},
    "left": {"hours": float},
    "plan": {},
    "note": {},
    "close": {},
    "reopen": {"why": str},
    "undo": {"event": int, "why": str},
}
OPTIONAL: dict[str, dict[str, type]] = {
    "pause": {"told": date},
    "add": {"kind": str},
    "edit": {"title": str, "kind": str},
    "due": {"date": date, "told": date, "agreed": bool},  # no date: it isn't known yet
    "estimate": {"draft": list, "left": float},
    "note": {"text": str},  # without one, it's cleared
    "plan": {"start": date, "due": date, "deploy": date, "steps": list},
    "close": {"dropped": bool},
}
USER = "user"  # who decided a pause, when it was them
NEEDS = {"why": "a reason", "by": "who decided it"}
CLEARABLE = {"start", "due", "deploy"}  # a plan's dates, which None clears


class CardError(ValueError):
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
class Stop:
    """Time it was blocked or paused. `until` is None while it still is."""

    start: date
    why: str
    by: str = ""  # who decided to pause it; blocked when there's nobody
    until: date | None = None

    @property
    def paused(self) -> bool:
        return bool(self.by)


@dataclass(frozen=True)
class Move:
    """A due date that changed. `new` is None while the new date isn't known."""

    on: date
    told: date  # when people heard, which the notice counts from
    old: date
    new: date | None
    why: str
    agreed: bool | None  # None when nobody said
    event: int  # the number of the last one that made it what it is
    paused_by: str = ""  # who decided the pause it came from


@dataclass
class Card:
    id: str
    events: list[Event]  # as recorded, with the ones taken back
    undone: set[int]
    title: str = ""
    kind: str = ""
    started: date | None = None
    closed: date | None = None
    dropped: bool = False
    finished: tuple[date, date | None] | None = None  # the first time, and the due date then
    reopened: list[tuple[date, date]] = field(default_factory=list)  # when closed, and when back
    stops: list[Stop] = field(default_factory=list)
    due: date | None = None
    due_set: date | None = None  # the day it was
    undated: bool = False  # its date was cleared, and the new one isn't known
    moves: list[Move] = field(default_factory=list)
    left_unanswered: list[Move] = field(default_factory=list)  # by the event just recorded
    estimates: list[tuple[date, float]] = field(default_factory=list)
    draft: list[float] = field(default_factory=list)  # low, likely, high, before the user's say
    left: tuple[date, float] | None = None
    plan: dict[str, Any] = field(default_factory=dict)
    note: str = ""

    @property
    def stopped(self) -> Stop | None:
        return self.stops[-1] if self.stops and self.stops[-1].until is None else None

    @property
    def state(self) -> str:
        if self.closed:
            return "dropped" if self.dropped else "closed"
        if self.stopped:
            return "paused" if self.stopped.paused else "blocked"
        return "in progress" if self.started else "not started"


def read(root: Path, card_id: str, problems: list[str]) -> Card | None:
    """The card as it stands, or None when there isn't one."""
    path, card_id = find(root, card_id, problems)
    return card_in(path, card_id, problems)


def card_in(path: Path, card_id: str, problems: list[str]) -> Card | None:
    unread: list[str] = []
    events = events_in(path, unread)
    problems += unread
    try:
        return replay(card_id, events)
    except CardError as error:
        if not unread:  # or that's why
            problems.append(f"{path}: {error}")
        return None


def events_in(path: Path, problems: list[str]) -> list[Event]:
    events = []
    for row in files.read_lines(path, problems, times=("time",)):
        try:
            events.append(event_in(row))
        except (CardError, KeyError, TypeError, ValueError):
            problems.append(f"couldn't read the event at {row.get('time')} in {path}")
    return events


def read_all(root: Path, problems: list[str]) -> list[Card]:
    folder = data.folder(root, "cards")
    names = sorted(name for name in files.names(folder, problems) if name.endswith(".jsonl"))
    found = [card_in(folder / name, name.removesuffix(".jsonl"), problems) for name in names]
    return [card for card in found if card]


def find(root: Path, card_id: str, problems: list[str]) -> tuple[Path, str]:
    """The card's file, and its id as first written: ex-12 is EX-12, as on any board, and they
    would be one file on some systems and two on others."""
    if not CARD_ID.fullmatch(card_id):
        raise CardError(f"{card_id!r} isn't a card's id, such as EX-12")
    folder = data.folder(root, "cards")
    there = files.names(folder, problems)
    if f"{card_id}.jsonl" not in there:
        for name in sorted(there):
            if name.casefold() == f"{card_id}.jsonl".casefold():
                card_id = name[: -len(".jsonl")]
                break
    return folder / f"{card_id}.jsonl", card_id


def event_in(row: dict[str, Any]) -> Event:
    """A saved event. Raises when a field is missing or isn't what it should be. One that this
    version doesn't know is left out, so a later version can add some."""
    what = row["what"]
    if type(row["number"]) is not int or what not in REQUIRED:
        raise TypeError
    kinds = {**REQUIRED[what], **OPTIONAL.get(what, {}), "why": str}
    about = {name: value for name, value in row.items() if name in kinds}
    for name, value in about.items():
        if kinds.get(name) is date and value is not None:
            about[name] = date.fromisoformat(value)
    if what == "plan" and "steps" in about:
        about["steps"] = [(date.fromisoformat(day), text) for day, text in about["steps"]]
    check(what, about)
    return Event(row["number"], row["time"], what, date.fromisoformat(row["on"]), about)


def record(
    root: Path,
    card_id: str,
    what: str,
    on: date,
    now: datetime | None = None,
    ask_agreed: bool = False,
    **about: Any,
) -> Card | None:
    """Record what happened to a card on that day, and give the card as it then stands: None
    once an `undo` has taken back its `add`. With `ask_agreed`, a move has to say whether the
    new date was agreed."""
    now = now or clock.now()
    check(what, about)
    dates = [on, *(value for value in about.values() if isinstance(value, date))]
    dates += [day for day, _ in about.get("steps", [])]
    for day in dates:
        if abs(day - now.date()) > FARTHEST:
            raise CardError(f"{day} is more than 5 years from now")
    for day in filter(None, (on, about.get("told"))):
        if day > now.date():
            raise CardError(f"{day} hasn't come yet")
    with data.locked(root):
        problems: list[str] = []
        path, card_id = find(root, card_id, problems)
        events = events_in(path, problems)
        if problems:  # what's missing could be what this doesn't fit
            raise CardError("; ".join(problems))
        number = max((event.number for event in events), default=0) + 1
        event = Event(number, now, what, on, about)
        after = replay(card_id, [*events, event])
        for move in unanswered(after) if ask_agreed else []:
            if move.event == number:
                raise CardError(
                    f"was {move.new} agreed with whoever is owed it? Ask the user, and add"
                    " --agreed or --not-agreed"
                )
        if after and ask_agreed:
            try:
                before = replay(card_id, events) if events else None
            except CardError:  # this repaired it, so there's nothing to compare with
                before = after
            had = {move.event for move in unanswered(before)}
            after.left_unanswered = [m for m in unanswered(after) if m.event not in had]
        files.append_lines(path, [row_of(event)])
        return after


def unanswered(card: Card | None) -> list[Move]:
    """The moves nobody has said were agreed or not."""
    return [move for move in card.moves if move.new and move.agreed is None] if card else []


def row_of(event: Event) -> dict[str, Any]:
    row = {"time": event.time.isoformat(timespec="seconds"), "number": event.number}
    row |= {"what": event.what, "on": event.on.isoformat()}
    for name, value in event.about.items():
        if name == "steps":
            value = [[day.isoformat(), text] for day, text in value]
        row[name] = value.isoformat() if isinstance(value, date) else value
    return row


def check(what: str, about: dict[str, Any]) -> None:
    """Raise unless the event has the fields it needs, and they're what they should be."""
    kinds = {**REQUIRED[what], **OPTIONAL.get(what, {}), "why": str}
    for name in REQUIRED[what]:
        if about.get(name) in (None, ""):
            raise CardError(f"`{what}` needs {NEEDS.get(name, f'its {name}')}")
    for name, value in about.items():
        if name not in kinds:
            raise CardError(f"`{what}` has no {name}")
        if value is None and what == "plan" and name in CLEARABLE:
            continue
        if kinds[name] is float:
            if not hours(value):
                raise CardError(f"{name} has to be hours, such as 6 or 2.5")
        elif type(value) is not kinds[name]:
            raise CardError(f"{name} can't be {value!r}")
        elif kinds[name] is str:
            check_text(name, value)
    draft = about.get("draft")
    if draft is not None and not (len(draft) == 3 and all(map(hours, draft))):
        raise CardError("a draft is three numbers of hours: low, likely and high")
    if draft and sorted(draft) != draft:
        raise CardError("a draft goes from low to high")
    for step in about.get("steps", []):
        check_text("a step", step[1])


def check_text(name: str, value: Any) -> None:
    """Raise unless it's a line of text that can be printed: one that can't would break every
    command that shows the card, and its history always will."""
    if type(value) is not str or not value.strip():
        raise CardError(f"{name} can't be empty")
    if value.splitlines() != [value]:
        raise CardError(f"{name} has to be one line")
    if any(unicodedata.category(character) == "Cc" for character in value):
        raise CardError(f"{name} has control characters")
    try:
        value.encode()
    except UnicodeEncodeError:
        raise CardError(f"{name} has characters that aren't text") from None


def hours(value: Any) -> bool:
    return type(value) in (int, float) and 0 <= value <= 10_000  # and so not nan


def replay(card_id: str, events: list[Event]) -> Card | None:
    """The card after its events, in the order they happened. Raises when one doesn't fit."""
    undone = undone_in(events)
    standing = [event for event in events if event.number not in undone and event.what != "undo"]
    if not standing:
        return None
    newest = events[-1]
    # Work can have begun before the card was added here, so adding it always comes first.
    standing.sort(key=lambda event: (event.what != "add", event.on, event.number))
    if standing[0].what != "add":
        if newest.what == "undo":
            raise CardError("that added the card, so undo everything else first")
        raise CardError(f"{card_id} isn't in worklog yet; add it first")
    card = Card(card_id, events, undone)
    for event in standing:
        try:
            APPLY[event.what](card, event)
        except CardError as error:
            if event is newest:
                raise
            raise CardError(
                f"that doesn't fit event {event.number} ({event.what}, {event.on}): {error}"
            ) from None
    return card


def undone_in(events: list[Event]) -> set[int]:
    undone: set[int] = set()
    known: dict[int, Event] = {}
    for event in events:
        if event.what == "undo":
            target = event.about["event"]
            if target not in known:
                raise CardError(f"there's no event {target} to undo")
            if known[target].what == "undo":
                raise CardError(f"event {target} is an undo; record what it took back again")
            if target in undone:
                raise CardError(f"event {target} is already undone")
            undone.add(target)
        if event.number in known:
            raise CardError(f"there are two events numbered {event.number}")
        known[event.number] = event
    return undone


# ---- what each event does ----


def add(card: Card, event: Event) -> None:
    if card.title:
        raise CardError(f"{card.id} is already in worklog")
    edit(card, event)


def edit(card: Card, event: Event) -> None:
    if not event.about.keys() & {"title", "kind"}:
        raise CardError("`edit` needs a title or a kind")
    card.title = event.about.get("title", card.title)
    card.kind = event.about.get("kind", card.kind)


def start(card: Card, event: Event) -> None:
    still_open(card, event)
    if card.started:
        raise CardError(f"{card.id} was started on {card.started}")
    if card.stopped:
        raise CardError(f"{card.id} is {card.state}; resume it first")
    card.started = event.on


def block(card: Card, event: Event) -> None:
    still_open(card, event)
    if card.stopped:
        raise CardError(f"{card.id} is already {card.state}")
    card.stops.append(Stop(event.on, event.why))


def pause(card: Card, event: Event) -> None:
    still_open(card, event)
    if not card.started:
        raise CardError(f"{card.id} hasn't started, so there's nothing to pause")
    if card.stopped and card.stopped.paused:
        raise CardError(f"{card.id} is already paused")
    end_stop(card, event.on)  # it can be blocked, and then set aside
    card.stops.append(Stop(event.on, event.why, event.about["by"]))
    if card.due:
        move(card, event, None, event.about["by"])
        return
    if "told" in event.about:
        raise CardError("only a due date that moves takes `told`")
    if card.undated:  # already cleared, and the last pause decides whose delay it is
        last, by = card.moves[-1], event.about["by"]
        why = f"{last.why}; then {event.why}"
        card.moves[-1] = replace(last, why=why, agreed=agreed_by(by), paused_by=by)


def resume(card: Card, event: Event) -> None:
    still_open(card, event)
    if not card.stopped:
        raise CardError(f"{card.id} isn't blocked or paused")
    end_stop(card, event.on)


def end_stop(card: Card, on: date) -> None:
    if card.stopped:
        card.stops[-1] = replace(card.stops[-1], until=on)


def due(card: Card, event: Event) -> None:
    still_open(card, event)
    new = event.about.get("date")
    if not new and "agreed" in event.about:
        raise CardError("say whether it was agreed once the new date is known")
    if new and new < event.on:
        raise CardError(f"{new} is before {event.on}, the day it was set")
    if card.due:
        if new == card.due:
            raise CardError(f"{card.id} is already due {new}")
        if not event.why:
            raise CardError("changing a due date needs a reason")
        move(card, event, new)
    elif not new:
        raise CardError(f"{card.id} has no due date to clear")
    elif card.undated:  # this is where that move ends
        if "told" in event.about:
            raise CardError("the notice counts from when the date was cleared, so no `told`")
        last = card.moves.pop()
        if new != last.old:  # or it's back to the same date, so nothing moved
            why = "; then ".join(filter(None, (last.why, event.why)))
            agreed = event.about.get("agreed", last.agreed)
            done = replace(last, new=new, why=why, agreed=agreed, event=event.number)
            card.moves.append(done)
        card.undated = False
    elif event.about.keys() & {"told", "agreed"}:
        raise CardError("only a due date that moves takes `told` or `agreed`")
    card.due, card.due_set = new, event.on
    if new:
        card.plan.pop("due", None)  # the proposal is settled


def move(card: Card, event: Event, new: date | None, paused_by: str = "") -> None:
    told, agreed = (
        event.about.get("told", event.on),
        event.about.get("agreed", agreed_by(paused_by)),
    )
    if told < card.due_set:
        raise CardError(f"{told} is before that due date was set, on {card.due_set}")
    card.moves.append(
        Move(event.on, told, card.due, new, event.why, agreed, event.number, paused_by)
    )
    card.due, card.undated = new, new is None


def agreed_by(paused_by: str) -> bool | None:
    """Someone else's pause is their delay to decide, so they've agreed to it."""
    return None if paused_by in ("", USER) else True


def estimate(card: Card, event: Event) -> None:
    still_open(card, event)
    if not event.about["hours"]:
        raise CardError("an estimate can't be 0 hours")
    if card.estimates:
        if not event.why:
            raise CardError("changing an estimate needs a reason")
        if "draft" in event.about:
            raise CardError("only a card's first estimate has a draft")
    card.estimates.append((event.on, event.about["hours"]))
    card.draft = event.about.get("draft", card.draft)
    # What was left goes with the estimate it was part of.
    card.left = (event.on, event.about["left"]) if "left" in event.about else None


def left(card: Card, event: Event) -> None:
    still_open(card, event)
    card.left = (event.on, event.about["hours"])


def plan(card: Card, event: Event) -> None:
    still_open(card, event)
    fields = {name: value for name, value in event.about.items() if name != "why"}
    if not fields:
        raise CardError("`plan` needs a start, a due date, a deploy day or steps")
    if "steps" in fields:
        fields["steps"] = sorted(fields["steps"])
    card.plan = {name: value for name, value in {**card.plan, **fields}.items() if value}


def note(card: Card, event: Event) -> None:
    card.note = event.about.get("text", "")


def close(card: Card, event: Event) -> None:
    still_open(card, event)
    card.dropped = event.about.get("dropped", False)
    if card.dropped and not event.why:
        raise CardError("dropping a card needs a reason")
    end_stop(card, event.on)
    card.closed = event.on
    if not card.dropped and not card.finished:
        # With its new date not known, the old one is the last that anyone was told.
        card.finished = (event.on, card.moves[-1].old if card.undated else card.due)
    card.left, card.plan = None, {}


def reopen(card: Card, event: Event) -> None:
    if not card.closed:
        raise CardError(f"{card.id} isn't closed")
    card.reopened.append((card.closed, event.on))
    card.closed, card.dropped = None, False
    card.due, card.undated = None, False  # the next date is a new agreement, not a move


def still_open(card: Card, event: Event) -> None:
    if card.closed:
        also = ""
        if card.closed == event.on:  # a day's events go in the order they're recorded
            also = ", or if this came before that, undo it and record both again"
        raise CardError(f"{card.id} was {card.state} on {card.closed}; reopen it first{also}")


APPLY = {
    "add": add,
    "edit": edit,
    "start": start,
    "block": block,
    "pause": pause,
    "resume": resume,
    "due": due,
    "estimate": estimate,
    "left": left,
    "plan": plan,
    "note": note,
    "close": close,
    "reopen": reopen,
}
