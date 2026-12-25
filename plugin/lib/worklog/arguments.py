"""Reading a command's arguments, for the ones that record what happened."""

from __future__ import annotations

from collections.abc import Set
from typing import Any

from worklog.events import EventError


def parse(
    args: list[str], options: Set[str], flags: Set[str] = frozenset(), many: Set[str] = frozenset()
) -> tuple[list[str], dict[str, Any]] | None:
    """What was given, and the options by name, those in `many` as lists; None when one is
    unknown, has no value or comes twice."""
    given: list[str] = []
    found: dict[str, Any] = {}
    waiting = iter(args)
    for arg in waiting:
        name = arg[2:]
        if not arg.startswith("--"):
            given.append(arg)
        elif name in flags and name not in found:
            found[name] = True
        elif name in options and (name in many or name not in found):
            value = next(waiting, None)
            if value is None or (value[:2] == "--" and value[2:] in options | flags):
                return None  # its value was left out
            found[name] = [*found.get(name, []), value] if name in many else value
        else:
            return None
    return given, found


def one_line(text: str) -> str:
    return " ".join(text.split())


def whole_number(text: str, what: str) -> int:
    if not text.isdecimal() or len(text) > 9:
        raise EventError(f"{text!r} isn't {what}")
    return int(text)
