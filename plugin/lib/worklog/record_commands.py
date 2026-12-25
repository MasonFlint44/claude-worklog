"""What `worklog decision`, `worklog lesson`, `worklog track-record` and `worklog one-on-one`
record and say."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from worklog import cards, data, display, records
from worklog.arguments import one_line, parse, whole_number
from worklog.config import Config
from worklog.dates import a_date, shown
from worklog.display import person, who_in
from worklog.events import EventError, check_text
from worklog.records import DECISION, LESSON, ONE_ON_ONE, TRACK_RECORD, Record

# Each command's arguments, after the number unless it's `add`, and its options besides --on
# and --why. The last argument can come more than once when it's `line`.
Command = tuple[list[str], set[str]]
ABOUT = {"card", "link"}
GENERAL = {"general", "not-general"}
OF_LESSON = {"happened", "changed", "share", *ABOUT}
UNDO: Command = (["event"], set())
COMMANDS: dict[str, dict[str, Command]] = {
    DECISION: {
        "add": (["text"], {"by", "until", *ABOUT}),
        "change": (["text"], {"by", "until", *ABOUT}),
        "edit": ([], {"text", "by", "until", "reason", *ABOUT}),
        "end": ([], set()),
        "undo": UNDO,
    },
    LESSON: {
        "add": (["text"], {"general", *OF_LESSON}),
        "edit": ([], {"text", *GENERAL, *OF_LESSON}),
        "shared": (["where"], set()),
        "undo": UNDO,
    },
    TRACK_RECORD: {
        "add": (["type", "text"], ABOUT),
        "edit": ([], {"type", "text", *ABOUT}),
        "undo": UNDO,
    },
    ONE_ON_ONE: {"add": (["who", "line"], set()), "note": (["line"], set()), "undo": UNDO},
}
LISTS = {
    DECISION: {"all"},
    LESSON: {"general", "to-share"},
    TRACK_RECORD: {"type", "from", "to"},
    ONE_ON_ONE: {"with"},
}
FLAGS = {"all", "to-share", *GENERAL}
OPTIONS = {"on", "why"}.union(
    *LISTS.values(), *(options for group in COMMANDS.values() for _, options in group.values())
)
A_DATE = re.compile(r"\d{4}-\d")  # what someone meant as one, right or not


def answer(root: Path, config: Config, args: list[str], problems: list[str]) -> list[str] | None:
    """The lines to print, or None when that's not how the command is used. What couldn't be
    read goes in `problems`."""
    parsed = parse(args, OPTIONS - FLAGS, FLAGS, {"share"})
    if parsed is None:
        return None
    match parsed:
        case [kind, "list"], options if options.keys() <= LISTS[kind]:
            return listed(config, kind, read(root, kind, problems), options)
        case [kind, "show", number], options if not options:
            wanted = a_number(kind, number)
            for record in read(root, kind, problems):
                if record.id == wanted:
                    return [*about(config, record), "", "What happened:", *history(record)]
            raise EventError("; ".join(problems) or f"there's no {records.NAMES[kind]} {wanted}")
        case [kind, command, *given], options if command in COMMANDS[kind]:
            names, allowed = COMMANDS[kind][command]
            dated = {"why"} if command == "edit" else {"why", "on"}
            if options.keys() - allowed - dated or options.keys() >= GENERAL:
                return None
            number = None
            if command != "add":
                if not given:
                    return None
                number = a_number(kind, given.pop(0))
            lines = names[-1:] == ["line"]
            if len(given) < len(names) or (len(given) > len(names) and not lines):
                return None
            fields = fields_in(root, {**dict(zip(names, given, strict=False)), **options})
            if lines:
                del fields["line"]
                fields["lines"] = [one_line(text) for text in given[len(names) - 1 :]]
            on = fields.pop("on", None) or a_date()
            after = records.record(root, config, kind, number, command, on, **fields)
            if after is None:
                return [f"{records.NAMES[kind]} {number} isn't there any more.".capitalize()]
            said = about(config, after)
            if command == "change" and "until" not in options:
                said += lost_end(after)
            return said
    return None


def lost_end(record: Record) -> list[str]:
    if not record.before[-1].had_end or until(record):
        return []
    return [
        "The one before had an end and this one has none; if it should, use"
        f" `worklog decision edit {record.id} --until END`."
    ]


def read(root: Path, kind: str, problems: list[str]) -> list[Record]:
    with data.locked(root):  # so a migration can't move them first
        return records.read_all(root, kind, problems)


def a_number(kind: str, text: str) -> int:
    return whole_number(text, f"the number of a {records.NAMES[kind]}")


def fields_in(root: Path, texts: dict[str, Any]) -> dict[str, Any]:
    """The event's fields, from the text they were given as."""
    fields: dict[str, Any] = {}
    for name, text in texts.items():
        if name in GENERAL:
            fields["general"] = name == "general"
            continue
        if name == "share":
            places = [one_line(place) for place in text]
            fields[name] = None if places == ["none"] else places
            continue
        text = one_line(text)
        if name == "on":
            fields[name] = a_date(text)
        elif name == "event":
            fields[name] = whole_number(text, "an event's number")
        elif name in ("by", "who"):
            fields[name] = who_in(text)
        elif text == "none" and name in {"until", "reason", "happened", "changed", *ABOUT}:
            fields[name] = None
        elif name == "until":
            fields |= an_end(root, text)
        elif name == "card":
            fields[name] = known(root, text)[0]
        else:
            fields[name] = text
    return fields


def an_end(root: Path, text: str) -> dict[str, Any]:
    """A day, a card that worklog has, or else whatever has to happen."""
    if A_DATE.match(text):
        return {"until": a_date(text)}
    if cards.CARD_ID.fullmatch(text):
        card_id, there = known(root, text)
        if there:
            return {"until_card": card_id}
    return {"until_then": text}


def known(root: Path, card_id: str) -> tuple[str, bool]:
    """The card's id as it was first written, and whether worklog has it."""
    problems: list[str] = []
    path, card_id = cards.find(root, card_id, problems)
    if problems:
        raise EventError("; ".join(problems))
    return card_id, path.exists()


# ---- what it says ----


def about(config: Config, record: Record) -> list[str]:
    says = {
        DECISION: about_decision,
        LESSON: about_lesson,
        TRACK_RECORD: about_line,
        ONE_ON_ONE: about_one,
    }
    return says[record.kind](config, record)


def title(record: Record) -> str:
    card = record.about.get("card")
    return record.about["text"] + (f" ({card})" if card else "")


def link(record: Record) -> list[str]:
    return [f"- Link: {record.about['link']}"] if "link" in record.about else []


def about_decision(config: Config, record: Record) -> list[str]:
    lines = [f"{record.id}. {title(record)}"]
    lines.append(f"- Decided {shown(record.on)} by {person(record.about['by'])}.")
    if record.why:
        lines.append(f"- Why: {record.why}")
    if record.ended:
        lines.append(f"- Ended {shown(record.ended[0])}: {record.ended[1]}")
    elif until(record):
        lines.append(f"- In force until {until(record)}.")
    if "until_then" in record.about and not record.ended:
        lines.append(f'- When that happens: `worklog decision end {record.id} --why "…"`.')
    lines += link(record)
    return lines + [
        f"- Until {shown(old.on)} it was: {old.text} (by {person(old.by)})"
        for old in reversed(record.before)
    ]


def until(record: Record) -> str:
    if "until" in record.about:
        return f"{shown(record.about['until'])}, that day included"
    if "until_card" in record.about:
        return f"{record.about['until_card']} is closed"
    return record.about.get("until_then", "").rstrip(".")


def about_lesson(config: Config, record: Record) -> list[str]:
    says = record.about
    general = " It's a general one." if says.get("general") else ""
    lines = [f"{record.id}. {title(record)}", f"- Learned {shown(record.on)}.{general}"]
    if "happened" in says:
        lines.append(f"- What happened: {says['happened']}")
    if "changed" in says:
        lines.append(f"- What changed: {says['changed']}")
    elif not general:
        lines.append("- Nothing has changed because of it yet.")
    lines += link(record)
    lines += [f"- Shared {shown(day)} in: {where}" for day, where in record.shared]
    if record.to_share:
        lines.append(f"- Still to share in: {', '.join(record.to_share)}")
    return lines


def about_line(config: Config, record: Record) -> list[str]:
    return [
        f"{record.id}. {title(record)}",
        f"- {type_name(config, record.about['type'])}, {shown(record.on)}.",
        *link(record),
    ]


def type_name(config: Config, type_id: str) -> str:
    return config.tables[TRACK_RECORD].get(type_id, {}).get("name", type_id)


def about_one(config: Config, record: Record) -> list[str]:
    first = f"{record.id}. 1:1 with {person(record.about['who'])}, {shown(record.on)}"
    return [first, *(f"- {line}" for line in record.about["lines"])]


def listed(config: Config, kind: str, found: list[Record], options: dict[str, Any]) -> list[str]:
    says = {
        DECISION: decisions,
        LESSON: lessons,
        TRACK_RECORD: track_record,
        ONE_ON_ONE: one_on_ones,
    }
    return says[kind](config, found, options)


def decisions(config: Config, found: list[Record], options: dict[str, Any]) -> list[str]:
    everything = "all" in options
    chosen = [record for record in found if everything or not record.ended]
    if not chosen:
        return ["There are no decisions." if everything else "No decisions are in force."]
    chosen.sort(key=lambda record: (bool(record.ended), record.id))
    rows = [["#", "Decision", "Decided", "In force until"]]
    for record in chosen:
        made = f"{shown(record.on)} by {person(record.about['by'])}"
        end = f"ended {shown(record.ended[0])}" if record.ended else until(record)
        rows.append([str(record.id), title(record), made, end])
    return display.table(rows)


def lessons(config: Config, found: list[Record], options: dict[str, Any]) -> list[str]:
    chosen = [
        record
        for record in found
        if ("general" not in options or record.about.get("general"))
        and ("to-share" not in options or record.to_share)
    ]
    if not chosen:
        return ["There are no such lessons." if options else "There are no lessons."]
    rows = [["#", "Lesson", "Learned", "What changed", "Still to share in"]]
    for record in chosen:
        general = " (general)" if record.about.get("general") else ""
        changed = record.about.get("changed", "" if general else "nothing yet")
        learned = shown(record.on) + general
        rows.append([str(record.id), title(record), learned, changed, ", ".join(record.to_share)])
    return display.table(rows)


def track_record(config: Config, found: list[Record], options: dict[str, Any]) -> list[str]:
    """By type, in the table's order, and by day."""
    types = config.tables[TRACK_RECORD]
    only = options.get("type")
    if only and only not in types and all(only != record.about["type"] for record in found):
        raise EventError(f"the track record has no type {only}, only {', '.join(types)}")
    first = a_date(options["from"]) if "from" in options else date.min
    last = a_date(options["to"]) if "to" in options else date.max
    chosen = [
        record
        for record in found
        if first <= record.on <= last and only in (None, record.about["type"])
    ]
    if not chosen:
        return [f"The track record has nothing{' for that' if options else ''} yet."]
    lines = []
    for type_id in dict.fromkeys([*types, *(record.about["type"] for record in chosen)]):
        those = [record for record in chosen if record.about["type"] == type_id]
        if those:
            lines += ["", f"{type_name(config, type_id)}:"]
        for record in sorted(those, key=lambda record: (record.on, record.id)):
            where = f" {record.about['link']}" if "link" in record.about else ""
            lines.append(f"- {shown(record.on)}: {title(record)}{where} [{record.id}]")
    return lines[1:]


def one_on_ones(config: Config, found: list[Record], options: dict[str, Any]) -> list[str]:
    """The latest first."""
    who = who_in(options["with"]).casefold() if "with" in options else None
    if who is not None:
        check_text("with", who)
    chosen = [record for record in found if who in (None, record.about["who"].casefold())]
    if not chosen:
        return [f"There are no 1:1s{' with ' + options['with'] if who else ''} yet."]
    chosen.sort(key=lambda record: (record.on, record.id), reverse=True)
    rows = [["#", "With", "Day", "Lines"]]
    for record in chosen:
        count = str(len(record.about["lines"]))
        rows.append([str(record.id), record.about["who"], shown(record.on), count])
    return display.table(rows)


def history(record: Record) -> list[str]:
    return display.history(record.events, record.undone, {})
