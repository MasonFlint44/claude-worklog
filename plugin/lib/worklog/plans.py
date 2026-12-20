"""Day plans: one file per workday, only ever added to.

    plans/<workday>.jsonl    {"time": …, "changes": [{"block": 3, "start": …, "end": …, "what": …},
                                                     {"block": 2, "dropped": true}]}

Each save is one line, so it's there whole or not at all. A block's last change is how it
stands now, and the earlier ones are what it was. So the file
also answers what the plan said at any moment, which is what a day is compared with: time
that has passed can't be planned again. What changed after the day got going is listed
beside it, so a day that was blown up doesn't look like one that went to plan.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from worklog import clock, config, data, files

# A block's fields, as they're saved. The last three can be left out.
FIELDS = {"start": str, "end": str, "what": str, "category": str, "card": str, "focus": bool}
OPTIONAL = {"category", "card", "focus"}


class PlanError(ValueError):
    """The change can't be made; the message says why."""


@dataclass(frozen=True)
class Block:
    start: datetime
    end: datetime
    what: str
    category: str | None = None
    card: str | None = None
    focus: bool = False

    def line(self) -> dict[str, Any]:
        row = {name: value for name, value in asdict(self).items() if value not in (None, False)}
        return {**row, "start": self.start.isoformat(), "end": self.end.isoformat()}


@dataclass(frozen=True)
class Change:
    """What one save did to one block. `old` is None when it was added, `new` when dropped."""

    time: datetime
    block: int
    old: Block | None
    new: Block | None


@dataclass
class Plan:
    history: list[Change]

    def at(self, moment: datetime) -> dict[int, Block]:
        """The plan as it stood then, by block number."""
        return self.after([change for change in self.history if change.time <= moment])

    def now(self) -> dict[int, Block]:
        return self.after(self.history)

    @staticmethod
    def after(changes: list[Change]) -> dict[int, Block]:
        blocks: dict[int, Block] = {}
        for change in changes:
            blocks.pop(change.block, None)
            if change.new:
                blocks[change.block] = change.new
        return dict(sorted(blocks.items(), key=lambda item: (item[1].start, item[0])))

    def planned(self, moment: datetime) -> list[Block]:
        """The blocks for that moment, as the plan stood then."""
        return [block for block in self.at(moment).values() if block.start <= moment < block.end]

    def changes(self) -> list[Change]:
        """What changed once the day was going, which is when a block first began while it
        was in the plan. Until then the plan is still being made."""
        saves = sorted({change.time for change in self.history})
        for saved, following in zip(saves, [*saves[1:], None], strict=True):
            first = min((block.start for block in self.at(saved).values()), default=None)
            if first and (following is None or first <= following):
                going = max(saved, first)
                return [change for change in self.history if change.time > going]
        return []


def read(root: Path, day: date, problems: list[str]) -> Plan:
    path = data.folder(root, "plans") / f"{day.isoformat()}.jsonl"
    history: list[Change] = []
    blocks: dict[int, Block | None] = {}
    for row in files.read_lines(path, problems, times=("time",)):
        try:
            time, saved = row["time"], [block_in(change) for change in row["changes"]]
        except (KeyError, TypeError, ValueError):
            problems.append(f"couldn't read the save at {row.get('time')} in {path}")
            continue
        for number, new in saved:
            history.append(Change(time, number, blocks.get(number), new))
            blocks[number] = new
    return Plan(history)


def block_in(change: dict[str, Any]) -> tuple[int, Block | None]:
    """A saved change's block number and the block, None when it was dropped. Raises when a
    field is missing or isn't what it should be."""
    if type(change["block"]) is not int:
        raise TypeError
    if change.get("dropped"):
        return change["block"], None
    fields = {name: change[name] for name in FIELDS if name in change}
    if any(type(value) is not FIELDS[name] for name, value in fields.items()):
        raise TypeError
    for name in ("start", "end"):
        fields[name] = datetime.fromisoformat(fields[name])
        if fields[name].tzinfo is None:
            raise ValueError
    return change["block"], Block(**fields)


def save(
    root: Path,
    day: date,
    changes: list[dict[str, Any]],
    day_starts: str,
    now: datetime | None = None,
) -> dict[int, Block]:
    """Add blocks to the day's plan, or change them, all or none, and give the plan as it
    then stands.

    A change is a block's fields, with `start` and `end` as "HH:MM". With `block`, its
    number, it changes the fields given; with `dropped` as well, it takes the block out of
    what's left of the day. None clears a field."""
    now = now or clock.now()
    with data.locked(root):
        problems: list[str] = []
        plan = read(root, day, problems)
        if problems:  # a block missed here could be overwritten or counted twice
            raise PlanError("; ".join(problems))
        blocks = plan.now()
        number = max((change.block for change in plan.history), default=0)
        rows = []
        for change in changes:
            if not isinstance(change, dict):
                raise PlanError(f"a change is a block's fields, not {change!r}")
            change = dict(change)
            block = change.pop("block", None)
            if block is not None and type(block) is not int:
                raise PlanError(f"block has to be a block's number, not {block!r}")
            old = blocks.get(block)
            if block is not None and old is None:
                raise PlanError(f"there's no block {block} in the plan for {day}")
            if old and old.end <= now:
                raise PlanError(f"block {block} ({old.what}) is over, so it can't change")
            if change.pop("dropped", False):
                if old is None or change:
                    raise PlanError("dropping a block takes its number and nothing else")
                del blocks[block]
                rows.append({"block": block, "dropped": True})
                continue
            new = changed(old, change, day, day_starts, now)
            if new == old:
                continue
            if old is None:
                number += 1
                block = number
            blocks[block] = new
            rows.append({"block": block, **new.line()})
        time = now.isoformat(timespec="seconds")
        path = data.folder(root, "plans") / f"{day.isoformat()}.jsonl"
        if rows:
            files.append_lines(path, [{"time": time, "changes": rows}])
        return read(root, day, problems).now()


def changed(
    old: Block | None, fields: dict[str, Any], day: date, day_starts: str, now: datetime
) -> Block:
    """The block with those fields, checked."""
    for name, value in fields.items():
        if name not in FIELDS:
            raise PlanError(f"a block has no field called {name}")
        if type(value) is not FIELDS[name] and not (name in OPTIONAL and value is None):
            raise PlanError(f"{name} can't be {value!r}")
    fields = {name: value or None for name, value in fields.items()}
    for name in ("start", "end"):
        if name in fields:
            if not config.TIME.fullmatch(fields[name] or ""):
                raise PlanError(f'{name} has to be a time such as "13:30"')
            fields[name] = clock.at(day, fields[name], day_starts)
    if "end" in fields and fields["end"] == clock.at(day, day_starts, day_starts):
        # To the very end of the workday, which is 23 or 25 hours when the clocks change.
        fields["end"] = clock.at(day + timedelta(days=1), day_starts, day_starts)
    if "focus" in fields:
        fields["focus"] = bool(fields["focus"])
    missing = [name for name in ("start", "end", "what") if not fields.get(name, old)]
    if missing:
        raise PlanError(f"a block needs {' and '.join(missing)}")
    new = replace(old, **fields) if old else Block(**fields)
    if new.end <= new.start:
        raise PlanError(f"{new.what} ends before it starts")
    if old and old.start <= now and new.start != old.start:
        raise PlanError(f"{old.what} has begun, so its start can't change")
    if new.end <= now:
        raise PlanError(f"{new.what} would be over already; to end a block now, drop it")
    return new
