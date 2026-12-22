"""What `worklog card` records and says."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from worklog import cards, data, days
from worklog.cards import Card, CardError, Move
from worklog.config import Config
from worklog.dates import a_date, shown

THE_USER = {cards.USER, "the user", "me", "i", "myself", "you"}  # any of these is them
FLAGS = {"all", "agreed", "not-agreed", "dropped"}
REPEATED = {"step"}
# Each command's arguments after the card, and its options besides --on and --why.
COMMANDS: dict[str, tuple[list[str], set[str]]] = {
    "add": (["title"], {"kind"}),
    "edit": ([], {"title", "kind"}),
    "start": ([], set()),
    "block": ([], set()),
    "pause": ([], {"by", "told"}),
    "resume": ([], set()),
    "due": (["date"], {"agreed", "not-agreed", "told"}),
    "estimate": (["hours"], {"draft", "left"}),
    "left": (["hours"], set()),
    "plan": ([], {"start", "due", "deploy", "step"}),
    "note": (["text"], set()),
    "close": ([], {"dropped"}),
    "reopen": ([], set()),
    "undo": (["event"], set()),
}
CLEARS = {"due": "date", "note": "text"}  # without it, the event clears what was there
DATES = {"date", "told", "start", "due", "deploy", "on"}


def answer(root: Path, config: Config, args: list[str], problems: list[str]) -> list[str] | None:
    """The lines to print, or None when that's not how the command is used. What couldn't be
    read goes in `problems`."""
    parsed = parse(args)
    if parsed is None:
        return None
    match parsed:
        case ["list"], options if options.keys() <= {"all"}:
            with data.locked(root):  # so a migration can't move them first
                found = cards.read_all(root, problems)
            return table(config, found, everything="all" in options)
        case ["show", card_id], options if not options:
            with data.locked(root):
                card = cards.read(root, card_id, problems)
            if card:
                return [*about(config, card), "", "What happened:", *history(config, card)]
            if problems:
                raise CardError("; ".join(problems))
            raise CardError(f"{card_id} isn't in worklog yet")
        case [command, card_id, *given], options if command in COMMANDS:
            names, allowed = COMMANDS[command]
            if len(given) != len(names) or options.keys() - allowed - {"on", "why"}:
                return None
            if {"agreed", "not-agreed"} <= options.keys():
                return None
            fields = fields_in(command, {**dict(zip(names, given, strict=True)), **options})
            if "kind" in fields and fields["kind"] not in config.rows("card-kinds"):
                kinds = ", ".join(config.rows("card-kinds"))
                raise CardError(f"there's no kind of card called {fields['kind']}, only {kinds}")
            on = fields.pop("on", None) or a_date()
            after = cards.record(
                root, card_id, command, on, ask_agreed=asks_agreed(config), **fields
            )
            if after is None:
                return [f"{card_id} isn't in worklog any more."]
            return [
                *about(config, after),
                *unanswered(after),
                *warnings(config, command, fields),
            ]
    return None


def parse(args: list[str]) -> tuple[list[str], dict[str, Any]] | None:
    """What was given, and the options by name; None when one is unknown, has no value or
    comes twice."""
    known = {"on", "why"}.union(*(options for _, options in COMMANDS.values()))
    given: list[str] = []
    options: dict[str, Any] = {}
    waiting = iter(args)
    for arg in waiting:
        name = arg[2:]
        if not arg.startswith("--"):
            given.append(arg)
        elif name in FLAGS and name not in options:
            options[name] = True
        elif name in known - FLAGS and (name in REPEATED or name not in options):
            value = next(waiting, None)
            if value is None or (value[:2] == "--" and value[2:] in known | FLAGS):
                return None  # its value was left out
            options[name] = [*options.get(name, []), value] if name in REPEATED else value
        else:
            return None
    return given, options


def fields_in(command: str, texts: dict[str, Any]) -> dict[str, Any]:
    """The event's fields, from the text they were given as."""
    fields: dict[str, Any] = {}
    for name, text in texts.items():
        if name in DATES:
            clears = text == "none" and command in ("due", "plan") and name not in ("on", "told")
            fields[name] = None if clears else a_date(text)
        elif name in ("hours", "left"):
            fields[name] = number(text)
        elif name == "draft":
            fields[name] = [number(part) for part in text.split("/")]
        elif name == "event":
            if not text.isdecimal() or len(text) > 9:
                raise CardError(f"{text!r} isn't an event's number")
            fields[name] = int(text)
        elif name == "not-agreed":
            fields["agreed"] = False
        elif name == "by":
            who = " ".join(text.split())
            fields[name] = cards.USER if who.lower() in THE_USER else who
        elif name == "step":
            fields["steps"] = [] if text == ["none"] else [a_step(step) for step in text]
        else:  # text goes on one line; a flag is just on
            fields[name] = " ".join(text.split()) if isinstance(text, str) else text
    if command == "due" and fields["date"] is None:
        del fields["date"]
    if command == "note" and fields["text"] == "none":
        del fields["text"]
    return fields


def number(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise CardError(f"{text!r} isn't a number of hours") from None
    return int(value) if value.is_integer() else value


def a_step(text: str) -> tuple[date, str]:
    day, _, what = text.partition(" ")
    if not what.strip():
        raise CardError(f"{text!r} isn't a step, such as '2027-01-12 PR ready'")
    return a_date(day), " ".join(what.split())


def unanswered(card: Card) -> list[str]:
    """What to do about moves that had an answer until this event, such as when the pause they
    came from is undone. Any other time it's asked before the move is saved."""
    on = {event.number: event.on for event in card.events}
    return [
        f"Nobody has said whether {shown(move.new)} was agreed: ask the user, then undo event"
        f" {move.event} and record it again with --on {on[move.event]}."
        for move in card.left_unanswered
    ]


def warnings(config: Config, command: str, fields: dict[str, Any]) -> list[str]:
    """Dates that are allowed, but may be a slip."""
    named = {"date": "It's due", "due": "It's due", "start": "It starts", "deploy": "It deploys"}
    return [
        f"{named[name]} on {shown(day)}, which isn't a working day."
        for name, day in fields.items()
        if command in ("due", "plan")
        and name in named
        and day
        and not days.step(config, day, 0).works
    ]


# ---- what it says ----


def about(config: Config, card: Card) -> list[str]:
    kind = config.tables["card-kinds"].get(card.kind, {}).get("name", card.kind)
    lines = [f"{card.id}: {card.title}" + (f" ({kind})" if kind else "")]
    lines.append(f"- {standing(config, card)}")
    if card.stops:
        lines += [f"- {line}" for line in stops(config, card)]
    if card.finished and card.reopened:
        lines.append(f"- First finished {shown(card.finished[0])}, {result(config, card)}.")
    if card.reopened:
        lines.append(f"- Reopened {', '.join(shown(back) for _, back in card.reopened)}.")
    if card.due and not card.closed:
        lines.append(f"- Due {shown(card.due)}.")
    elif card.undated and not card.closed:
        lines.append(f"- Its due date was {shown(card.moves[-1].old)}; the new one isn't known.")
    lines += [f"- {moved(config, move)}" for move in card.moves]
    if card.estimates:
        lines.append(f"- {estimated(card)}")
    lines += [f"- {line}" for line in planned(card)]
    if card.note:
        lines.append(f"- Note: {card.note}")
    return lines


def standing(config: Config, card: Card) -> str:
    if card.closed:
        text = f"{card.state.capitalize()} {shown(card.closed)}"
        if card.started and not card.dropped:
            text += f", after {taken(config, card, card.closed)}"
        if card.finished and not card.dropped and not card.reopened:
            text += f"; {result(config, card)}"
        return f"{text}."
    if not card.started:
        return f"{card.state.capitalize()}."
    so_far = taken(config, card, a_date())
    return f"{card.state.capitalize()}, started {shown(card.started)}: {so_far} so far."


def taken(config: Config, card: Card, end: date) -> str:
    """Working days from the start through that day, both included, without the ones between
    being closed and reopened."""
    # After a flight west, what was just recorded can be tomorrow's.
    end = max(end, card.started, *(stop.start for stop in card.stops))
    count = days.step(config, card.started, 0).works + worked(config, card.started, end)
    for closed, back in card.reopened:
        if card.started <= closed < back:
            count -= worked(config, closed, back) - days.step(config, back, 0).works
    stopped = sum(
        worked(config, max(stop.start, card.started), stop.until or end)
        for stop in card.stops
        if (stop.until or end) >= card.started
    )
    return working_days(count) + (f" ({stopped} blocked or paused)" if stopped else "")


def worked(config: Config, start: date, end: date) -> int:
    """The working days after `start`, through `end`."""
    return sum(day.works for day in days.through(config, start, end))


def working_days(count: int) -> str:
    return f"{count} working day{'' if count == 1 else 's'}"


def result(config: Config, card: Card) -> str:
    """The first time it was finished, against its due date then."""
    finished, due = card.finished
    if due is None:
        return "it had no due date"
    if finished == due:
        return "on time"
    count = worked(config, *sorted((finished, due)))
    if finished < due:
        return f"{working_days(count)} early" if count else "on time"
    return f"{working_days(count)} late" if count else "late, by days off only"


def stops(config: Config, card: Card) -> list[str]:
    return [
        f"{'Paused' if stop.paused else 'Blocked'} {shown(stop.start)}"
        + (f" to {shown(stop.until)}" if stop.until else ", and still is")
        + (f", by {person(stop.by)}" if stop.paused else "")
        + f": {stop.why}"
        for stop in card.stops
    ]


def moved(config: Config, move: Move) -> str:
    new = f"to {shown(move.new)}" if move.new else "with no new date yet"
    if move.told > move.old:
        notice = "said only after it had passed"
    else:
        notice = f"{working_days(worked(config, move.told, move.old))}' notice"
        notice = notice.replace("day' ", "day's ")
    how = f", after a pause by {person(move.paused_by)}" if move.paused_by else ""
    theirs = move.paused_by not in ("", cards.USER)  # and so agreed, which goes without saying
    if asks_agreed(config) and move.agreed is not None and not (theirs and move.agreed):
        how += ", agreed" if move.agreed else ", not agreed"
    return f"Moved {shown(move.on)} from {shown(move.old)} {new}, {notice}{how}: {move.why}"


def person(name: str) -> str:
    return "you" if name == cards.USER else name


def asks_agreed(config: Config) -> bool:
    return "agreed-dates" in config.rows("standards")


def estimated(card: Card) -> str:
    said = [f"{hours:g} h" for _, hours in card.estimates]
    text = f"Estimate {said[0]}" + "".join(f", then {hours}" for hours in said[1:])
    if card.draft:
        text += f" (drafted as {'/'.join(f'{hours:g}' for hours in card.draft)})"
    if card.left:
        text += f"; {card.left[1]:g} h left on {shown(card.left[0])}"
    return f"{text}."


def planned(card: Card) -> list[str]:
    names = {"start": "Planned start", "due": "Proposed due date", "deploy": "Deploy day"}
    lines = [f"{names[name]}: {shown(card.plan[name])}" for name in names if name in card.plan]
    return lines + [f"By {shown(day)}: {what}" for day, what in card.plan.get("steps", [])]


def history(config: Config, card: Card) -> list[str]:
    lines = []
    for event in card.events:
        hidden = {"why"} if asks_agreed(config) else {"why", "agreed"}
        parts = [said(name, value) for name, value in event.about.items() if name not in hidden]
        if CLEARS.get(event.what, "") not in {"", *event.about}:
            parts.append("cleared")
        text = f"{event.number}. {shown(event.on)} {event.what}"
        text += "".join(f", {part}" for part in parts if part)
        text += f": {event.why}" if event.why else ""
        recorded = event.time.date()
        text += f" (recorded {shown(recorded)})" if recorded != event.on else ""
        lines.append(text + (" [undone]" if event.number in card.undone else ""))
    return lines


def said(name: str, value: Any) -> str:
    if value is None:
        return f"{name} cleared"
    if isinstance(value, bool):
        return name if value else f"not {name}"
    if isinstance(value, date):
        return f"{name} {shown(value)}"
    if name == "steps":
        return "; ".join(f"{shown(day)} {what}" for day, what in value) or "steps cleared"
    if name == "draft":
        return f"draft {'/'.join(f'{hours:g}' for hours in value)}"
    return f"{name} {value}"


def table(config: Config, found: list[Card], everything: bool) -> list[str]:
    """Open cards by due date, the ones without a date last, and then closed ones."""
    chosen = [card for card in found if everything or not card.closed]
    if not chosen:
        return ["There are no cards." if everything else "There are no open cards."]
    chosen.sort(key=lambda card: (bool(card.closed), card.due or date.max, card.id))
    rows = [["Card", "Title", "State", "Due", "Next"], ["---"] * 5]
    for card in chosen:
        due = shown(card.due) if card.due else "not known" * (card.undated and not card.closed)
        if "due" in card.plan:
            due = f"{due}, proposed {shown(card.plan['due'])}".removeprefix(", ")
        following = [f"{shown(day)} {what}" for day, what in card.plan.get("steps", [])[:1]]
        rows.append([card.id, card.title, card.state, due, *(following or [""])])
    escaped = [[cell.replace("|", "\\|").replace("\n", " ") for cell in row] for row in rows]
    return [f"| {' | '.join(row)} |" for row in escaped]
