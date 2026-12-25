"""Who hears what, where posts go, and what a meeting needs, from the tables of people,
projects, posts, channels and meetings. A project's notes are a file of their own:

    projects/<project>.md    what the system is, and what to know before touching it
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from worklog import data, days, files
from worklog.config import Config, Row, title_key

NOTES = """# {name}

<!-- What's true of it now, for whoever works on it next. A decision, a question to ask and a
person each have a place of their own in worklog, so they don't go here. -->

## What it is

## Where things are

## Before you touch it

## How it works

## Not known yet

## Sources
"""


def to_tell(config: Config, project: str) -> dict[str, Row | None]:
    """Who hears when the date of a card in that project moves, by id: None for someone who
    isn't in the people table, or is off, so nobody is left out without a word."""
    people = config.rows("people")
    named = config.rows("projects").get(project, {}).get("tell")
    return {person: people.get(person) for person in named or config.settings["tell"].value}


def takes(channel: Row, post: str, project: str = "") -> bool:
    """Whether that kind of post goes there. Without a project, only a channel for all of them
    does."""
    return post in channel.get("posts", []) and for_project(channel, project)


def for_project(channel: Row, project: str) -> bool:
    return not channel.get("projects") or project in channel["projects"]


def meeting(config: Config, title: str) -> Row | None:
    """The meeting with that title, however it's spaced or capitalized."""
    wanted = title_key(title)
    for row in config.rows("meetings").values():
        if title_key(row["name"]) == wanted:
            return row
    return None


def before_meeting(config: Config, row: Row, on: date) -> list[days.Day]:
    """The days back to the one its prep is due, which is the last, for the one on that date."""
    before = row.get("prep_days", 1)
    return days.add(config, on, -before) if before else [days.step(config, on, 0)]


def notes(root: Path, project: str) -> Path:
    return data.folder(root, "projects") / f"{project}.md"


def with_notes(root: Path, problems: list[str]) -> list[str]:
    """The projects that have notes, by id."""
    there = files.names(data.folder(root, "projects"), problems)
    return sorted(name.removesuffix(".md") for name in there if name.endswith(".md"))


def start_notes(root: Path, project: str, name: str) -> tuple[Path, bool]:
    """The project's notes, and whether they were just made."""
    with data.locked(root):
        path = notes(root, project)
        if path.exists() or path.is_symlink():
            return path, False
        path.parent.mkdir(parents=True, exist_ok=True)
        files.write(path, NOTES.format(name=name))
        return path, True
