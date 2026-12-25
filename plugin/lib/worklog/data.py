"""The data folder's format: which version each kind of file is in, and where a session may
write.

format.json holds a version for each kind of file. A kind that isn't there is at version 1,
so a new kind needs no migration. A session looks up only the kind it's using; anything else
in the file is for other versions of worklog. Each version knows one version of each kind:

    the same as the folder's         the normal folder, such as entries/
    another one, or it can't tell    migrate/<kind>-<its version>/, such as migrate/entries-1/

The second happens in a session still open from before an update, and in an updated one until
the folder is migrated. So nothing lands among files in a format it doesn't fit, and recording
never waits for a migration, which puts these back later. A session can only add there: to
read or change anything, the versions have to match. Versions already released rely on this
rule and the lock, so they can't change.
"""

from __future__ import annotations

import fcntl
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from worklog import files, paths

KINDS = {
    "settings": 1,
    "entries": 1,
    "plans": 1,
    "cards": 1,
    "follow-ups": 1,
    "records": 1,
    "board": 1,
    "projects": 1,
}
LOCK = ".lock"
SYNC_LOCK = ".sync.lock"  # held for a whole sync or migration; see sync.py
GITIGNORE = paths.PLUGIN_ROOT / "config" / "gitignore"
LOCK_WAIT = 2.0  # seconds; a hook gets 10. Nothing may hold the lock for longer than this

ABOUT = "Written by worklog. Don't edit: it says which format each kind of file is in."

RECORDING = """# Whether worklog records, and the folders it never records.
# A change reaches every open session right away.

on = true
ignored = []  # full paths, such as "~/personal"; everything inside counts too
"""


class DataError(Exception):
    """The data folder can't be used as it is; the message says why, for the user."""


class LockedError(DataError):
    """Another process has the folder."""


def create(root: Path) -> None:
    """Make a data folder, keeping any file that's there. format.json comes last, since a
    folder without it isn't set up."""
    if (root / paths.FORMAT).exists():
        raise DataError(f"{root} is already set up")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, text in {".gitignore": GITIGNORE.read_text(), "recording.toml": RECORDING}.items():
        if not (root / name).exists():
            files.write(root / name, text)
    files.write(root / paths.FORMAT, json.dumps({"about": ABOUT, **KINDS}, indent=2) + "\n")


def version(root: Path, kind: str) -> int:
    """The version the folder has that kind of file in."""
    path = root / paths.FORMAT
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise DataError(f"couldn't read {path} ({error})") from error
    version = found.get(kind, 1) if isinstance(found, dict) else None
    if type(version) is not int or version < 1:
        raise DataError(f"couldn't read the version of the {kind} in {path}")
    return version


def check(root: Path, kind: str) -> None:
    """Raise unless this version of worklog can use that kind of file as it is."""
    mine, theirs = KINDS[kind], version(root, kind)
    if theirs > mine:
        raise DataError(
            f"a newer worklog has updated the {kind} in {root}; restart this session, or update"
            " worklog if that doesn't help"
        )
    if theirs < mine:
        raise DataError(f"the {kind} in {root} are in an older format and need migrating")
    if kind != "entries" and set_aside(root, kind):
        # They'd look empty, and what's saved now would be lost when they're put back. Entries
        # can still be added; reading them says what's missing.
        raise DataError(f"the {kind} in {root} are being migrated, so they can't be used yet")


def problems(root: Path) -> list[str]:
    """What keeps this version from using the folder. Entries are recorded all the same."""
    found = []
    for kind in KINDS:
        try:
            check(root, kind)
        except DataError as error:
            found.append(str(error))
    return list(dict.fromkeys(found))


def folder(root: Path, kind: str, *, adding: bool = False) -> Path:
    """The folder for that kind of file. With `adding`, which only makes sense for a kind
    whose lines stand alone, it's one to put back later when the versions don't match."""
    try:
        check(root, kind)
    except DataError:
        if not adding:
            raise
        return root / "migrate" / f"{kind}-{KINDS[kind]}"
    return root / kind


def set_aside(root: Path, kind: str) -> bool:
    """Whether any of that kind are in migrate/, in a folder named <kind>-<version>…, waiting to be
    put back."""
    return any((root / "migrate").glob(f"{kind}-[0-9]*"))


@contextmanager
def locked(root: Path, wait: float = LOCK_WAIT, lock: str = LOCK) -> Iterator[None]:
    """Hold the folder while finding where to write and writing there, so files can't move
    or change in between. The system releases it if the process dies."""
    if not (root / paths.FORMAT).exists():
        raise DataError(f"{root} isn't set up as a worklog folder")
    handle = os.open(root / lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        until = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > until:
                    raise LockedError(f"{root} has been locked for over {wait:g} seconds") from None
                time.sleep(0.01)
        yield
    finally:
        os.close(handle)
