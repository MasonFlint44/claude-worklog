"""Reading and adding to files, where a problem is named, never hidden."""

from __future__ import annotations

import errno
import json
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

TEXT = re.compile(rb'"(?:[^"\\]|\\.)*(?:"|\\?$)')  # in JSON, up to the end if it's cut off


def read(path: Path, problems: list[str]) -> str:
    """The file's text, "" when there's none."""
    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        broken_link(path, problems)
    except OSError as error:
        problems.append(f"couldn't read {path} ({error.strerror})")
    except UnicodeDecodeError:
        problems.append(f"couldn't read {path} (it isn't UTF-8 text)")
    return ""


def names(folder: Path, problems: list[str]) -> set[str]:
    """What's in the folder, empty when there's none, without the hidden files that editors
    and macOS leave."""
    try:
        return {path.name for path in folder.iterdir() if not path.name.startswith(".")}
    except FileNotFoundError:
        broken_link(folder, problems)
    except OSError as error:
        problems.append(f"couldn't read {folder} ({error.strerror})")
    return set()


def broken_link(path: Path, problems: list[str]) -> None:
    """Name the link when the path, or the folder it's in, links to nothing."""
    for link in (path, path.parent):
        if link.is_symlink() and not link.exists():
            problems.append(f"couldn't read {link} (it links to something that isn't there)")


def write(path: Path, text: str) -> None:
    """Write the whole file or, if that fails, leave what was there. A link stays a link, and
    the file it leads to changes: settings may be kept with the user's dotfiles."""
    path = path.resolve()
    new = path.with_name(f".{path.name}.new")
    try:
        new.write_text(text, encoding="utf-8")
        new.replace(path)
    except OSError:
        new.unlink(missing_ok=True)
        raise


def append_lines(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    """Add rows to a JSONL file, all or none. A crash can cut off the last line, so what's
    left of one is removed first. The caller holds the data folder's lock."""
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b", buffering=0) as out:
        out.seek(0)
        before = out.read()
        last = before.rpartition(b"\n")[2]
        size = len(before)
        if cut_off(last):
            size -= len(last)
            out.truncate(size)
        elif last:  # a whole line, with no line end: an editor's doing
            text = "\n" + text
        # A folder's name can hold bytes that aren't text; this writes them as JSON escapes.
        line = text.encode("utf-8", "backslashreplace")
        if out.write(line) != len(line):
            out.truncate(size)
            raise OSError(errno.ENOSPC, "no room to write", str(path))


def cut_off(line: bytes) -> bool:
    """Whether a file's last line was left by a crash: its braces, outside any text, never
    close. A typo in a whole line isn't that, and is kept for the user to fix."""
    bare = TEXT.sub(b"", line)
    return bare.count(b"{") > bare.count(b"}")


def read_lines(
    path: Path, problems: list[str], times: tuple[str, ...] = ()
) -> list[dict[str, Any]]:
    """A JSONL file's rows, with the fields in `times` as datetimes. A last line that was cut
    off is skipped; any other that can't be read is a problem."""
    try:
        lines = path.read_bytes().split(b"\n")
    except FileNotFoundError:
        broken_link(path, problems)
        return []
    except OSError as error:
        problems.append(f"couldn't read {path} ({error.strerror})")
        return []
    rows = []
    for number, line in enumerate(lines, 1):
        row = row_in(line, times)
        if row is not None:
            rows.append(row)
        elif line.strip() and not (number == len(lines) and cut_off(line)):
            problems.append(f"couldn't read line {number} of {path}")
    return rows


def row_in(line: bytes, times: tuple[str, ...] = ()) -> dict[str, Any] | None:
    try:
        row = json.loads(line)
        for name in times:
            if name in row:
                row[name] = datetime.fromisoformat(row[name])
                if row[name].tzinfo is None:
                    return None  # it can't be compared with the others
    except (ValueError, TypeError, RecursionError):
        return None
    return row if isinstance(row, dict) else None
