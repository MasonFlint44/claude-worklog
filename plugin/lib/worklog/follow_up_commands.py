"""What `worklog wait`, `worklog action` and `worklog follow-ups` record and say."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from worklog import cards, data, days, follow_ups
from worklog.arguments import one_line, parse
from worklog.card_commands import said
from worklog.config import Config
from worklog.dates import a_date, shown
from worklog.events import EventError
from worklog.follow_ups import ACTION, WAIT, FollowUp

# Each command's event, its arguments, after the number unless it adds one, and its options
# besides --on and --why.
Command = tuple[str, list[str], set[str]]
SHARED = {"card", "what"}
COMMANDS: dict[str, dict[str, Command]] = {
    WAIT: {
        "add": (WAIT, ["who", "what"], {"type", "card", "pr", "where", "then", "by", "ask-by"}),
        "asked": ("asked", [], {"by", "where"}),
        "nudged": ("nudged", [], {"by"}),
        "by": ("by", ["date"], set()),
        "close": ("close", ["outcome"], set()),
        "edit": ("edit", [], {"who", "type", "pr", "where", "then", *SHARED}),
    },
    ACTION: {
        "add": (ACTION, ["what", "date"], {"card", "repeat"}),
        "move": ("move", ["date"], set()),
        "done": ("done", [], set()),
        "skip": ("skip", [], set()),
        "drop": ("drop", [], set()),
        "edit": ("edit", [], {"repeat", *SHARED}),
    },
    "follow-ups": {"undo": ("undo", ["event"], set())},
}
OPTIONS = {"on", "why"}.union(
    *(options for group in COMMANDS.values() for _, _, options in group.values())
)
FLAGS = {"open", "all"}
DATES = {"date", "by", "ask-by", "on"}
NAMES = {"what": "text", "ask-by": "ask_by"}  # what an event calls them, when it's not the same
LINK = re.compile(r"https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)(?:[/?#].*)?")
REPEATED = {"weekly": "week", "monthly": "month", "yearly": "year"}


def answer(root: Path, config: Config, args: list[str], problems: list[str]) -> list[str] | None:
    """The lines to print, or None when that's not how the command is used. What couldn't be
    read goes in `problems`."""
    parsed = parse(args, OPTIONS, FLAGS)
    if parsed is None:
        return None
    match parsed:
        case ["follow-ups"], options if len(options) < 2 and options.keys() <= FLAGS:
            found = read(root, problems)
            if "all" in options:
                return table(config, found) if found else ["There are no follow-ups."]
            found = [item for item in found if not item.closed]
            if "open" in options:
                return table(config, found) if found else ["There are no open follow-ups."]
            return what_is_due(config, found, all_read=not problems)
        case ["follow-ups", "show", number], options if not options:
            wanted = a_number(number)
            for item in read(root, problems):
                if item.id == wanted:
                    return [*about(config, item), "", "What happened:", *history(item)]
            raise EventError("; ".join(problems) or f"there's no follow-up {wanted}")
        case [group, command, *given], options if command in COMMANDS.get(group, {}):
            what, names, allowed = COMMANDS[group][command]
            number = None
            if command != "add":
                if not given:
                    return None
                number = a_number(given.pop(0))
            if len(given) != len(names) or options.keys() - allowed - {"on", "why"}:
                return None
            fields = fields_in(root, what, {**dict(zip(names, given, strict=True)), **options})
            if what == WAIT and "type" not in fields:
                fields["type"] = "other"
            on = fields.pop("on", None) or a_date()
            after = follow_ups.record(root, config, number, what, on, **fields)
            if after is None:
                return [f"{number} isn't a follow-up any more."]
            return [
                *about(config, after),
                *following(after, what),
                *warnings(config, what, after, fields),
            ]
    return None


def read(root: Path, problems: list[str]) -> list[FollowUp]:
    with data.locked(root):  # so a migration can't move them first
        return follow_ups.read_all(root, problems)


def a_number(text: str) -> int:
    if not text.isdecimal() or len(text) > 9:
        raise EventError(f"{text!r} isn't a follow-up's number")
    return int(text)


def fields_in(root: Path, what: str, texts: dict[str, str]) -> dict[str, Any]:
    """The event's fields, from the text they were given as."""
    fields: dict[str, Any] = {}
    for name, text in texts.items():
        text = one_line(text)
        name_there = NAMES.get(name, name)
        if name in DATES:
            fields[name_there] = None if text == "none" and what == "by" else a_date(text)
        elif name == "event":
            fields[name] = a_number(text)
        elif text == "none" and what == "edit" and name in follow_ups.CLEARS:
            fields[name] = None
        elif name == "card":  # as it was first written, when it's in worklog
            problems: list[str] = []
            fields[name] = cards.find(root, text, problems)[1]
            if problems:
                raise EventError("; ".join(problems))
        elif name == "pr":
            link = LINK.fullmatch(text)
            fields[name] = f"{link[1]}#{link[2]}" if link else text
        elif name == "repeat":
            text = re.sub(r"^(every )?(1 )?|s$| (of|in) (the|each|every) month$", "", text.lower())
            fields[name] = REPEATED.get(text, text)
        else:
            fields[name_there] = text
    if fields.get("date", "") is None:
        del fields["date"]
    return fields


def following(item: FollowUp, what: str) -> list[str]:
    if what == "close" and item.then:
        return [f"Next: {item.then}"]
    return []


def warnings(config: Config, what: str, item: FollowUp, fields: dict[str, Any]) -> list[str]:
    """Dates that are allowed, but may be a slip."""
    dates = [day for name, day in fields.items() if name in ("date", "by", "ask_by")]
    if what in ("done", "skip") and not item.closed:
        dates.append(item.when)
    return [
        f"{shown(day)} isn't a working day." for day in dates if not days.step(config, day, 0).works
    ]


# ---- what it says ----


def about(config: Config, item: FollowUp) -> list[str]:
    lines = [f"{item.id}. {title(item)}", f"- {standing(config, item)}"]
    if item.kind == WAIT:
        kind = config.tables["wait-types"].get(item.type, {}).get("name", item.type)
        lines.append(f"- Type: {kind}")
    if item.repeat:
        lines.append(f"- Repeats: every {every(item.repeat)}")
    for name, label in (("where", "Ask in" if item.ask_by else "Asked in"), ("then", "Next")):
        if getattr(item, name) and not item.closed:
            lines.append(f"- {label}: {getattr(item, name)}")
    lines += [
        f"- Moved {shown(move.on)} from {shown(move.old)} to {shown(move.new)}: {move.why}"
        for move in item.moves
    ]
    return lines


def every(repeat: str) -> str:
    if "working" in repeat:
        return f"month, on the {repeat}"
    return repeat + "s" * repeat[0].isdecimal()


def title(item: FollowUp) -> str:
    named = ", ".join(filter(None, [item.card, item.pr]))
    who = f"{item.who}: " if item.who else ""
    return f"{who}{item.text}" + (f" ({named})" if named else "")


def standing(config: Config, item: FollowUp) -> str:
    if item.closed:
        how = "Dropped" if item.dropped else "Closed" if item.kind == WAIT else "Done"
        return f"{how} {shown(item.closed)}" + (f": {item.outcome}" if item.outcome else ".")
    if item.kind == ACTION:
        return f"To do {when(item.when)}.{last_done(item)}"
    if item.ask_by:
        return f"Not asked yet; ask {when(item.ask_by)}."
    text = f"Waiting since {shown(item.asked)}"
    if item.nudges:
        times = f" ({len(item.nudges)} times)" if len(item.nudges) > 1 else ""
        text += f", nudged {shown(max(item.nudges))}{times}"
    day = follow_ups.due(config, item)
    if day is None:
        return f"{text}; when to nudge isn't known, since the type {item.type} doesn't say."
    return f"{text}; nudge {when(day)}."


def when(day: date) -> str:
    today = a_date()
    late = " (today)" if day == today else ", which has passed" if day < today else ""
    return f"on {shown(day)}{late}"


def last_done(item: FollowUp) -> str:
    return f" Last done {shown(max(item.done))}." if item.done else ""


def what_is_due(config: Config, found: list[FollowUp], all_read: bool = True) -> list[str]:
    """What needs the user by today, the earliest first, with what to do about it. A wait whose
    date can't be worked out is there too, since it would never come up otherwise."""
    dates = {item.id: follow_ups.due(config, item) for item in found}
    today = a_date()
    chosen = [item for item in found if (dates[item.id] or today) <= today]
    chosen.sort(key=lambda item: (dates[item.id] or date.min, item.id))
    later = len(found) - len(chosen)
    more = f"{later} more {'is' if later == 1 else 'are'} open, for later (`--open` lists them)."
    if not chosen:
        none = "Nothing is due." if all_read else "Nothing is due in what could be read."
        return [none, *([more] if later else [])]
    lines = []
    for item in chosen:
        lines += about(config, item)
        how = config.rows("wait-types").get(item.type, {}).get("how")
        if item.asked and how:
            lines.append(f"- To nudge: {how}")
        lines.append("")
    kinds = {"ask" if item.ask_by else item.kind for item in chosen}
    lines.append("What to do:")
    if kinds & {WAIT, "ask"}:
        lines.append(
            "- Before a nudge or a question is drafted, look for the answer: where it was asked,"
            " its card or pull request, and a search for the subject since then. If it's there,"
            ' `worklog wait close N "what came of it"`, then do what was next.'
        )
    if WAIT in kinds:
        lines.append("- No answer: draft the nudge. Once it's sent, `worklog wait nudged N`.")
    if "ask" in kinds:
        lines.append("- Not asked yet: draft the question. Once it's sent, `worklog wait asked N`.")
    if ACTION in kinds:
        lines.append(
            "- To do: `worklog action done N`, or a new date with the user's reason:"
            ' `worklog action move N DATE --why "…"`.'
        )
    return [*lines, *([more] if later else [])]


def table(config: Config, found: list[FollowUp]) -> list[str]:
    """By when each is due, and then the closed ones, the latest first."""
    rows = [["#", "What", "State"], ["---"] * 3]
    dates = {item.id: follow_ups.due(config, item) or date.min for item in found}
    still = sorted((i for i in found if not i.closed), key=lambda i: (dates[i.id], i.id))
    over = sorted((i for i in found if i.closed), key=lambda i: (i.closed, i.id), reverse=True)
    rows += [[str(item.id), title(item), standing(config, item)] for item in [*still, *over]]
    return [f"| {' | '.join(cell.replace('|', chr(92) + '|') for cell in row)} |" for row in rows]


def history(item: FollowUp) -> list[str]:
    lines = []
    for event in item.events:
        parts = [said(name, value) for name, value in event.about.items() if name != "why"]
        if event.what == "by" and "date" not in event.about:
            parts.append("cleared")
        text = f"{event.number}. {shown(event.on)} {event.what}"
        text += "".join(f", {part}" for part in parts) + (f": {event.why}" if event.why else "")
        recorded = event.time.date()
        text += f" (recorded {shown(recorded)})" if recorded != event.on else ""
        lines.append(text + (" [undone]" if event.number in item.undone else ""))
    return lines
