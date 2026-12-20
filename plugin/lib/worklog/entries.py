"""Entries: the log itself, one line for each message, action or note, as it happens.

    entries/<date>/<session>.jsonl    {"time": …, "kind": …, "folder": …, …}

Each session has its own file, so sessions never write to the same one. The date is the
calendar's, so recording needs no settings; which workday a late night belongs to is worked
out when it's read. Times are to the microsecond, so no two lines are the same and a
migration can tell what it has already put back. What was typed is never kept, only when and where.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from worklog import clock, data, files, recording

SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # it names a file


def add(
    root: Path, session: str, kind: str, folder: str, now: datetime | None = None, **about: Any
) -> bool:
    """Record an entry, and say whether it was: not while recording is off, or in an ignored
    folder. Fields that are None are left out."""
    if not SESSION.fullmatch(session):
        raise ValueError(f"{session!r} isn't a session id")
    before = recording.load(root)
    if not before.allows(folder):
        return False
    now = now or clock.now()
    if now.tzinfo is None:
        raise ValueError(f"{now} has no time zone")
    entry = {"time": now.isoformat(timespec="microseconds"), "kind": kind, "folder": folder}
    entry.update((name, value) for name, value in about.items() if value is not None)
    with data.locked(root):
        # It may have just changed. Only then is the folder looked up again, since a slow disk
        # here would keep every session waiting.
        latest = recording.load(root)
        if latest != before and not latest.allows(folder):
            return False
        where = data.folder(root, "entries", adding=True)
        files.append_lines(where / now.date().isoformat() / f"{session}.jsonl", [entry])
    return True


def read(root: Path, day: date, day_starts: str, problems: list[str]) -> list[dict[str, Any]]:
    """The workday's entries from every session, in order, with `time` as a datetime and the
    `session` each came from."""
    found = []
    with data.locked(root):  # so a migration can't move files halfway through
        if data.set_aside(root, "entries"):
            problems.append(f"some entries are in {root / 'migrate'}, so they're missing here")
        for name in (day.isoformat(), (day + timedelta(days=1)).isoformat()):
            folder = data.folder(root, "entries") / name
            for path in sorted(folder / name for name in files.names(folder, problems)):
                if path.suffix != ".jsonl":
                    continue
                for entry in files.read_lines(path, problems, times=("time",)):
                    if "time" not in entry:
                        problems.append(f"an entry in {path} has no time: {entry}")
                    elif clock.workday(entry["time"], day_starts) == day:
                        found.append({**entry, "session": path.stem})
    return sorted(found, key=lambda entry: entry["time"])
