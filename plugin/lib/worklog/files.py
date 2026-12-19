"""Reading the files a user or an add-on writes, where a problem is named, never hidden."""

from __future__ import annotations

from pathlib import Path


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
