"""What `worklog board` keeps and says. Claude quotes it, so it always says how old it is."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from worklog import board, clock, data, display
from worklog.arguments import parse
from worklog.board import Board, OnBoard
from worklog.config import Config
from worklog.dates import a_date, shown

AGAIN = "Before you quote a card, read it again on the board, or say when this was read."


def answer(root: Path, config: Config, args: list[str], problems: list[str]) -> list[str] | None:
    """The lines to print, or None when that's not how the command is used. What couldn't be
    read goes in `problems`."""
    parsed = parse(args, set(board.FIELDS))
    if parsed is None:
        return None
    match parsed:
        case [], options if not options:
            found = read(root, problems)
            return [*(table(config, found) if found else never(problems)), *how(config)]
        case ["show", card_id], options if not options:
            found = read(root, problems)
            if found is None:
                return [*never(problems), *how(config)]
            card = found.card(board.shown(card_id))
            if card is None:
                return [f"{card_id} wasn't in the read of the board {at(found.read)}."]
            read_at = [f"- In the read of the board {at(found.read)}."] * (not card.known)
            return [*about(config, card), *read_at, AGAIN]
        case ["save"], options if not options:
            rows = board.rows_in(sys.stdin.read())
            board.save(root, rows)
            return [f"Saved {len(rows)} card{'s' * (len(rows) != 1)}.", *unknown(config, rows)]
        case ["card", card_id], options if options:
            fields = dict(options)
            if "due" in fields:
                day = fields["due"]
                fields["due"] = None if day == "none" else a_date(day).isoformat()
            board.change(root, card_id, fields)
            found = read(root, problems)
            card = found.card(board.shown(card_id)) if found else None
            return about(config, card) if card else [f"Saved {card_id}."]
    return None


def read(root: Path, problems: list[str]) -> Board | None:
    with data.locked(root):  # so another session can't be halfway through a change
        return board.read(root, problems)


def never(problems: list[str]) -> list[str]:
    return [
        "What was saved of the board can't be read." if problems else "It hasn't been read yet."
    ]


def how(config: Config) -> list[str]:
    """How to read it."""
    where, query = (config.settings[name].value for name in ("board", "board_query"))
    if not where:
        return ["Where the board is isn't set. Ask the user, and offer to set `board`."]
    return [f"The board: {where}" + (f"\nThe user's open cards: {query}" if query else "")]


def table(config: Config, found: Board) -> list[str]:
    changed = [card for card in found.cards.values() if card.changed]
    lines = [f"The board as read {at(found.read)}{since(len(changed))}:"]
    if not found.cards:
        return [lines[0][:-1] + ", with no cards."]
    rows = [["Card", "Title", "Status", "Due", *["Changed"] * bool(changed)]]
    for card in found.cards.values():
        cells = [card.id, card.about.get("title", ""), card.about.get("status", ""), due(card)]
        since_then = ", ".join(f"{name} {at(time)}" for name, time in card.changed.items())
        rows.append([*cells, *[since_then] * bool(changed)])
    lines += display.table(rows)
    return [*lines, *unknown(config, [card.about for card in found.cards.values()]), AGAIN]


def since(count: int) -> str:
    return f", with {count} card{'s' * (count != 1)} changed or read again since" * bool(count)


def about(config: Config, card: OnBoard) -> list[str]:
    """One card, with when each field was read: one can be much older than the other."""
    title = f": {card.about['title']}" if "title" in card.about else ""
    lines = [f"{card.id}{title}"]
    for name, value in (("status", card.about.get("status")), ("due", due(card))):
        known = f"{value}, as of {at(card.times[name])}" if value else "not known"
        lines.append(f"- {name.capitalize()}: {known}")
    if link := link_to(config, card.id):
        lines.append(f"- {link}")
    return [*lines, *unknown(config, [card.about])]


def due(card: OnBoard) -> str:
    if "due" not in card.about:
        return ""
    return shown(a_date(card.about["due"])) if card.about["due"] else "none"


def link_to(config: Config, card_id: str) -> str:
    return config.settings["card_link"].value.replace("{card}", card_id)


def unknown(config: Config, rows: list[dict[str, Any]]) -> list[str]:
    """The statuses the workflow doesn't have. They're the board's to choose, so they're kept."""
    known = {row["name"].casefold() for row in config.rows("statuses").values()}
    found = dict.fromkeys(row["status"] for row in rows if "status" in row)
    return [
        f"The workflow has no status called {status}; if it should, offer to add it to the"
        " statuses table."
        for status in found
        if status.casefold() not in known
    ]


def at(moment: datetime) -> str:
    """When, with how long ago once that's another day."""
    here, now = moment.astimezone(), clock.now().astimezone()
    days = (now.date() - here.date()).days
    ago = f" ({days} day{'s' * (days != 1)} ago)" if days > 0 else ""
    return f"{shown(here.date())} {here:%H:%M}{ago}"
