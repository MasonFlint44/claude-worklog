"""Entries: the log itself, one line for each message, action or note, as it happens.

    entries/<workday>/<session>.jsonl    {"time": …, "kind": …, "folder": …, …}

Each session has its own file, so sessions never write to the same one. What was typed is
never kept, only when and where.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from worklog import clock, config, data, files, recording

SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # it names a file


def add(
    root: Path, session: str, kind: str, folder: str, now: datetime | None = None, **about: Any
) -> bool:
    """Record an entry, and say whether it was: not while recording is off, or in an ignored
    folder. Fields that are None are left out."""
    if not SESSION.fullmatch(session):
        raise ValueError(f"{session!r} isn't a session id")
    if not recording.load(root).allows(folder):
        return False
    now = now or clock.now()
    day = clock.workday(now, config.day_starts(root))
    entry = {"time": now.isoformat(timespec="seconds"), "kind": kind, "folder": folder}
    entry.update((name, value) for name, value in about.items() if value is not None)
    with data.locked(root):
        where = data.folder(root, "entries", adding=True)
        files.append_lines(where / day.isoformat() / f"{session}.jsonl", [entry])
    return True


def read(root: Path, day: date, problems: list[str]) -> list[dict[str, Any]]:
    """The workday's entries from every session, in order, with `time` as a datetime and the
    `session` each came from."""
    folder = data.folder(root, "entries") / day.isoformat()
    found = []
    for name in sorted(files.names(folder, problems)):
        if name.endswith(".jsonl"):
            for entry in files.read_lines(folder / name, problems, times=("time",)):
                if "time" in entry:
                    found.append({**entry, "session": name.removesuffix(".jsonl")})
                else:
                    problems.append(f"an entry in {folder / name} has no time: {entry}")
    return sorted(found, key=lambda entry: entry["time"])
