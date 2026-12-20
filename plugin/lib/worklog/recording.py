"""Whether to record, and where not to: recording.toml in the data folder.

It's apart from the settings so that every open session, whatever its version, reads the
same file, and a folder that's just been ignored is ignored everywhere at once. So its format
can't change, except by adding fields that older versions can do without.

Anything wrong with it means nothing is recorded, since what's private isn't known.
"""

# ruff: noqa: PTH111, PTH116, PTH117 (os.path never raises for a folder that's gone)

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from worklog.data import DataError

FILE = "recording.toml"


@dataclass(frozen=True)
class Recording:
    on: bool
    ignored: tuple[str, ...]  # full paths
    unknown: tuple[str, ...] = ()  # fields from a later version, or misspelled

    def allows(self, folder: str | Path) -> bool:
        """Whether work in `folder` is recorded. An ignored folder covers everything in it,
        however it's reached: through a link, or in other letter case on a Mac."""
        if not self.on:
            return False
        if not self.ignored:
            return True
        if not os.path.isabs(folder):
            return False  # where it is isn't known
        ignored = {name for path in self.ignored for name in names(path)}
        # Where it is, and how it was reached: a link in an ignored folder is in it too.
        paths = (Path(os.path.realpath(folder)), Path(os.path.normpath(folder)))
        return not any(ignored & names(str(up)) for path in paths for up in (path, *path.parents))


def names(path: str) -> set[str | tuple[int, int]]:
    """What a folder is known by: its real path, and its place on disk, which is the same in
    any letter case. One that's gone has only its path."""
    real = os.path.realpath(path)
    try:
        about = os.stat(real)
    except OSError:
        return {real}
    return {real, (about.st_dev, about.st_ino)}


def load(root: Path) -> Recording:
    path = root / FILE
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as error:
        raise stopped(path, str(error)) from error
    on, ignored = found.get("on"), found.get("ignored")
    if not isinstance(on, bool):
        raise stopped(path, "`on` has to be true or false")
    if not isinstance(ignored, list) or not all(isinstance(item, str) for item in ignored):
        raise stopped(path, "`ignored` has to be a list of folders")
    full = [os.path.expanduser(item) for item in ignored]
    for item, expanded in zip(ignored, full, strict=True):
        if not os.path.isabs(expanded):
            raise stopped(path, f"{item!r} isn't a full path")
    return Recording(on, tuple(full), tuple(found.keys() - {"on", "ignored"}))


def stopped(path: Path, why: str) -> DataError:
    return DataError(f"nothing is being recorded, because {path} can't be used: {why}")
