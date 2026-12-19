"""The data folder's format: which version each kind of file is in, and where a session may
write.

format.json holds a version for each kind of file. A kind that isn't there is at version 1,
so a new kind needs no migration. Each version of worklog knows one version of each kind:

    the same as the folder's     the normal folder, such as entries/
    older than the folder's      migrate/<kind>-<version>/, such as migrate/entries-1/

The second is a session still open from before an update. Nothing it adds can land among
files in a format it doesn't know; a migration converts it later. It can only add: to read
or change anything, it has to be restarted. This rule and the lock are what versions already
released rely on, so they can't change.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from worklog import paths

KINDS = {"settings": 1, "entries": 1, "plans": 1}
LOCK = ".lock"
LOCK_WAIT = 2.0  # seconds; a hook gets 10, and nothing holds the lock for long

RECORDING = """# Whether worklog records, and the folders it never records.
# A change reaches every open session right away.

on = true
ignored = []  # full paths, such as "~/personal"; everything inside counts too
"""


class DataError(Exception):
    """The data folder can't be used as it is; the message says why, for the user."""


def create(root: Path) -> None:
    """Make a data folder, keeping any file that's there. format.json comes last, since a
    folder without it isn't set up."""
    if (root / paths.FORMAT).exists():
        raise DataError(f"{root} is already set up")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, text in {".gitignore": f"{LOCK}\n", "recording.toml": RECORDING}.items():
        if not (root / name).exists():
            (root / name).write_text(text, encoding="utf-8")
    (root / paths.FORMAT).write_text(json.dumps(KINDS, indent=2) + "\n", encoding="utf-8")


def versions(root: Path) -> dict[str, int]:
    path = root / paths.FORMAT
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DataError(f"couldn't read {path} ({error})") from error
    if not isinstance(found, dict) or not all(type(v) is int and v > 0 for v in found.values()):
        raise DataError(f"couldn't read {path} (it isn't a version for each kind of file)")
    return found


def folder(root: Path, kind: str, *, adding: bool = False) -> Path:
    """The folder for that kind of file. With `adding`, which only makes sense for a kind
    whose lines stand alone, a session older than the folder gets one of its own."""
    mine, theirs = KINDS[kind], versions(root).get(kind, 1)
    if theirs > mine and adding:
        return root / "migrate" / f"{kind}-{mine}"
    check(root, kind)
    return root / kind


def check(root: Path, kind: str) -> None:
    """Raise if this version of worklog can't read that kind of file."""
    mine, theirs = KINDS[kind], versions(root).get(kind, 1)
    if theirs > mine:
        raise DataError(
            f"a newer worklog has updated the {kind} in {root}; restart this session, or update"
            " worklog if that doesn't help"
        )
    if theirs < mine:
        raise DataError(f"the {kind} in {root} are in an older format and need migrating")


@contextmanager
def locked(root: Path, wait: float = LOCK_WAIT) -> Iterator[None]:
    """Hold the folder while finding where to write and writing there, so files can't move
    or change in between. The system releases it if the process dies."""
    handle = os.open(root / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        until = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise DataError(f"{root} has been locked for over {wait:g} seconds") from None
                time.sleep(0.01)
        yield
    finally:
        os.close(handle)
