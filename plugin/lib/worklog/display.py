"""What the commands that show cards, follow-ups and records have in common."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date
from typing import Any

from worklog import cards
from worklog.arguments import one_line
from worklog.dates import shown
from worklog.events import Event

THE_USER = {cards.USER, "the user", "me", "i", "myself", "you"}  # any of these is them


LABELS = {"until_card": "until closed:", "until_then": "until"}


def who_in(text: str) -> str:
    """Who is meant, as it's saved."""
    who = one_line(text)
    return cards.USER if who.lower() in THE_USER else who


def person(name: str) -> str:
    return "you" if name == cards.USER else name


def table(rows: list[list[str]]) -> list[str]:
    """In Markdown, the first row being the names of the columns."""
    escaped = [[cell.replace("|", "\\|").replace("\n", " ") for cell in row] for row in rows]
    escaped.insert(1, ["---"] * len(rows[0]))
    return [f"| {' | '.join(row)} |" for row in escaped]


def history(
    events: list[Event],
    undone: Collection[int],
    clears: Mapping[str, str],
    hidden: Collection[str] = (),
) -> list[str]:
    """What happened, by number. An event in `clears` without that field cleared it."""
    lines = []
    for event in events:
        parts = [
            said(name, value)
            for name, value in event.about.items()
            if name != "why" and name not in hidden
        ]
        if clears.get(event.what, "") not in {"", *event.about}:
            parts.append("cleared")
        text = f"{event.number}. {shown(event.on)} {event.what}"
        text += "".join(f", {part}" for part in parts if part)
        text += f": {event.why}" if event.why else ""
        recorded = event.time.date()
        text += f" (recorded {shown(recorded)})" if recorded != event.on else ""
        lines.append(text + (" [undone]" if event.number in undone else ""))
    return lines


def said(name: str, value: Any) -> str:
    name = LABELS.get(name, name)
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
    if isinstance(value, list):
        return f"{name} {'; '.join(value)}"
    return f"{name} {value}"
