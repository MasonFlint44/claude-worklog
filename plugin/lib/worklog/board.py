"""The board as it was last read, and what's known to have changed on it since.

    board/board.jsonl    {"time": …, "what": "read", "cards": [{"card": "EX-1", "title": …,
                          "status": "Review", "due": "2027-01-14"}]}
                         {"time": …, "what": "card", "card": "EX-1", "status": "Done"}

A new read replaces the file: the board has its own history. A `card` line is one card that
was changed or read again since. A field that wasn't read, or was
empty, isn't there, and a due date of null is a card without one. Each field keeps the time
it was read, since a card whose status just changed can still have an old due date.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from worklog import clock, data, files
from worklog.arguments import one_line
from worklog.events import EventError, check_text

FIELDS = ("title", "status", "due")
EXAMPLE = '[{"card": "EX-1", "title": "Export", "status": "Review", "due": "2027-01-14"}]'


@dataclass
class OnBoard:
    """A card as the board last had it, and when each field was read."""

    id: str
    about: dict[str, Any] = field(default_factory=dict)
    times: dict[str, datetime] = field(default_factory=dict)
    changed: dict[str, datetime] = field(default_factory=dict)  # the ones since the whole read

    @property
    def known(self) -> bool:
        """Whether there's anything to say with the time it was read."""
        return bool(self.about.keys() & {"status", "due"})


@dataclass
class Board:
    read: datetime
    cards: dict[str, OnBoard]  # by id, whatever its case

    def card(self, card_id: str) -> OnBoard | None:
        return self.cards.get(card_id.casefold())


def file(root: Path) -> Path:
    return data.folder(root, "board") / "board.jsonl"


def read(root: Path, problems: list[str]) -> Board | None:
    """The board as far as worklog knows it, or None when it was never read."""
    path = file(root)
    board = None
    for row in files.read_lines(path, problems, times=("time",)):
        try:
            if row["what"] == "read":
                board = Board(row["time"], {})
                rows = row["cards"]
            else:
                rows = [row]
            for about in rows:
                put(board, about, row["time"], changed=row["what"] != "read")
        except (AttributeError, EventError, KeyError, TypeError):
            problems.append(f"couldn't read the line at {row.get('time')} in {path}")
    return board


def put(board: Board, row: dict[str, Any], time: datetime, changed: bool) -> None:
    about = {name: row[name] for name in FIELDS if name in row}
    check(row["card"], about)
    card = board.cards.setdefault(row["card"].casefold(), OnBoard(row["card"]))
    card.about |= about
    card.times |= dict.fromkeys(about, time)
    if changed:
        card.changed |= dict.fromkeys(about, time)


def check(card_id: Any, about: dict[str, Any]) -> None:
    """Raise unless each is what it should be. What a status is called is the board's to say."""
    check_text("a card's id", card_id)
    for name, value in about.items():
        if name != "due":
            if not isinstance(value, str):
                raise EventError(f"the {name} of {card_id} has to be text, not {value!r}")
            check_text(f"the {name} of {card_id}", value)
        elif value is not None:
            try:
                date.fromisoformat(value)
            except (TypeError, ValueError):
                raise EventError(
                    f"the due date of {card_id} has to be like 2027-01-31, or null, not {value!r}"
                ) from None


def rows_in(text: str) -> list[dict[str, Any]]:
    """The cards in what Claude read from the board, as JSON."""
    try:
        rows = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise EventError(f"that isn't JSON ({error}); it's a list, such as {EXAMPLE}") from None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise EventError(f"the cards have to be a list, such as {EXAMPLE}")
    seen = set()
    for row in rows:
        if "card" not in row:
            raise EventError(f"each card needs its id as `card`, such as {EXAMPLE}")
        if unknown := sorted(row.keys() - {"card", *FIELDS}):
            raise EventError(f"a card has {', '.join(FIELDS)}, not {', '.join(unknown)}")
        clean(row)
        check(row["card"], {name: row[name] for name in FIELDS if name in row})
        if row["card"].casefold() in seen:
            raise EventError(f"{row['card']} is in it twice")
        seen.add(row["card"].casefold())
    return rows


def clean(row: dict[str, Any]) -> None:
    """Keep what a board has as it can be kept: on one line, without what can't be shown. A
    title or status that's empty is left out."""
    if type(row["card"]) is int:
        row["card"] = str(row["card"])
    for name in ("card", "title", "status"):
        if isinstance(row.get(name), str):
            row[name] = shown(row[name])
        if name != "card" and name in row and row[name] in (None, ""):
            del row[name]


def shown(text: str) -> str:
    """The text on one line, without what can't be shown."""
    text = "".join(" " if unicodedata.category(c) == "Cc" else c for c in text)
    return one_line(text.encode("utf-8", "replace").decode())


def save(root: Path, rows: list[dict[str, Any]], now: datetime | None = None) -> None:
    """Keep a read of the board in place of the last one."""
    line = {"time": stamp(now), "what": "read", "cards": rows}
    with data.locked(root):
        path = file(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        files.write(path, json.dumps(line, ensure_ascii=False) + "\n")


def change(root: Path, card_id: str, about: dict[str, Any], now: datetime | None = None) -> None:
    """Keep what one card says now."""
    card_id = shown(card_id)
    about = {name: shown(value) if name != "due" else value for name, value in about.items()}
    check(card_id, about)
    with data.locked(root):
        problems: list[str] = []
        if read(root, problems) is None:
            raise EventError("; ".join(problems) or "the board hasn't been saved yet; save it all")
        line = {"time": stamp(now), "what": "card", "card": card_id, **about}
        files.append_lines(file(root), [line])


def stamp(now: datetime | None) -> str:
    return (now or clock.now()).isoformat(timespec="seconds")
