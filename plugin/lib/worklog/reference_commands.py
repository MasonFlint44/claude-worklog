"""What `worklog project`, `worklog channels` and `worklog meetings` say."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from worklog import cards, data, display, reference
from worklog.arguments import one_line, parse
from worklog.config import Config, Row
from worklog.dates import a_date, holidays, shown
from worklog.events import EventError

COMMANDS = {"project", "channels", "meetings"}


def answer(root: Path, config: Config, args: list[str], problems: list[str]) -> list[str] | None:
    """The lines to print, or None when that's not how the command is used. What couldn't be
    read goes in `problems`."""
    parsed = parse(args, {"project", "card", "on"})
    if parsed is None:
        return None
    match parsed:
        case ["project", "list"], options if not options:
            return [*projects(root, config, problems), *off(config)]
        case ["project", "show", project], options if not options:
            return [*about(root, config, a_project(config, project), problems), *off(config)]
        case ["project", "notes", project], options if not options:
            name = config.rows("projects")[a_project(config, project)]["name"]
            path, new = reference.start_notes(root, project, name)
            return [str(path), *["They're new, with only headings so far."] * new]
        case ["channels"], options if not options:
            return [*channels(config), *off(config)]
        case ["channels", post], options if options.keys() <= {"project"} or options.keys() <= {
            "card"
        }:
            if "card" in options:
                project = project_of(root, options["card"], problems)
            else:
                project = a_project(config, options["project"]) if options else ""
            return [*takers(config, a_post(config, post), project), *off(config)]
        case ["meetings"], options if not options:
            return [*meetings(config), *off(config)]
        case ["meetings", title], options if options.keys() == {"on"}:
            return [*meeting(config, title, options), *off(config)]
    return None


def off(config: Config) -> list[str]:
    """What the tables may be missing."""
    if not config.missing_addons:
        return []
    names = ", ".join(name for name, folder in config.addons.items() if not folder)
    return [f"This leaves out anything from add-ons that aren't on here: {names or 'unknown'}."]


def a_project(config: Config, project: str) -> str:
    there = config.rows("projects")
    if project not in there:
        known = f"only {', '.join(there)}" if there else "and none in the projects table yet"
        raise EventError(". ".join([f"there's no project called {project}, {known}", *off(config)]))
    return project


def a_post(config: Config, post: str) -> str:
    there = config.rows("posts")
    if post not in there:
        known = f"there's no kind of post called {post}, only {', '.join(there)}"
        raise EventError(". ".join([known, *off(config)]))
    return post


def project_of(root: Path, card_id: str, problems: list[str]) -> str:
    with data.locked(root):
        card = cards.read(root, card_id, problems)
    if card is None:
        raise EventError("; ".join(problems) or f"{card_id} isn't in worklog yet")
    return card.project


def names(config: Config, table: str, ids: list[str]) -> str:
    """The rows by name, one that isn't there by its id."""
    rows = config.tables[table]
    return ", ".join(rows.get(row_id, {}).get("name", row_id) for row_id in ids)


# ---- projects ----


def projects(root: Path, config: Config, problems: list[str]) -> list[str]:
    noted = reference.with_notes(root, problems)
    there = config.rows("projects")
    rows = [["Project", "Name", "About", "Told of moved dates", "Notes"]]
    for project, row in there.items():
        people = reference.to_tell(config, project)
        told = ", ".join(row["name"] if row else person for person, row in people.items())
        notes = "yes" if project in noted else "no"
        rows.append([project, row["name"], row.get("text", ""), told, notes])
    lines = display.table(rows) if there else ["There are no projects in the projects table yet."]
    if gone := [project for project in noted if project not in there]:
        lines.append(f"There are notes for {', '.join(gone)}, not in the projects table.")
    return lines


def about(root: Path, config: Config, project: str, problems: list[str]) -> list[str]:
    row = config.rows("projects")[project]
    lines = [f"{row['name']}" + (f": {row['text']}" if "text" in row else "")]
    lines += told(config, project) or ["- Nobody is named to hear when a card's date moves."]
    noted = project in reference.with_notes(root, problems)
    for channel in config.rows("channels").values():
        if channel.get("projects") and reference.for_project(channel, project):
            lines.append(f"- {channel_line(config, channel)}")
    for found in config.rows("meetings").values():
        if found.get("project") == project:
            lines.append(f"- Meeting: {found['name']}")
    with data.locked(root):
        found = cards.read_all(root, problems)
    open_cards = [card for card in found if card.project == project and not card.closed]
    for card in sorted(open_cards, key=lambda card: card.id):
        lines.append(f"- {card.id}: {card.title} ({card.state})")
    lines.append(
        f"- Notes: {reference.notes(root, project)}" if noted else "- It has no notes yet."
    )
    return lines


def told(config: Config, project: str) -> list[str]:
    """Who hears that a date moved, and how they like to. It says when that isn't known."""
    if project and project not in config.rows("projects"):
        return [
            f"- Who hears when a date moves isn't known: {project} isn't in the projects table,"
            " or is off."
        ]
    lines = []
    for person, row in reference.to_tell(config, project).items():
        line = f"- Tell {row['name'] if row else person} when a date moves."
        if row is None:
            line += " They aren't in the people table, or are off: ask the user."
        elif row.get("updates"):
            line += f" Updates: {row['updates']}"
        lines.append(line)
    if not lines and config.missing_addons:
        lines.append("- Who hears when a date moves may be set by an add-on that isn't on here.")
    return lines


# ---- channels ----


def channel_line(config: Config, channel: Row) -> str:
    posts = kinds(config, channel)
    line = channel["name"] + (f" takes: {posts}." if posts else ".")
    return line + (f" {channel['text']}" if channel.get("text") else "")


def kinds(config: Config, channel: Row) -> str:
    """The kinds of post it takes, without the ones that are off."""
    off = {post for post, row in config.tables["posts"].items() if not row["on"]}
    return names(config, "posts", [post for post in channel.get("posts", []) if post not in off])


def channels(config: Config) -> list[str]:
    there = config.rows("channels")
    if not there:
        return ["There are no channels in the channels table yet."]
    rows = [["Channel", "What it's for", "Posts", "Projects"]]
    for channel in there.values():
        of = names(config, "projects", channel.get("projects", [])) or "every one"
        posts = kinds(config, channel)
        rows.append([channel["name"], channel.get("text", ""), posts, of])
    return display.table(rows)


def takers(config: Config, post: str, project: str) -> list[str]:
    """Where that kind of post goes."""
    kind = config.rows("posts")[post]
    there = config.rows("channels").values()
    of = f" for {names(config, 'projects', [project])}" if project else ""
    lines = [f"{kind['name']}{of}: {kind['text']}"]
    found = [channel for channel in there if reference.takes(channel, post, project)]
    lines += [": ".join(filter(None, [f"- {row['name']}", row.get("text")])) for row in found]
    others = [row for row in there if post in row.get("posts", []) and row not in found]
    if others and not project:
        lines.append("Only for a project:")
        lines += [
            f"- {row['name']} ({names(config, 'projects', row['projects'])})" for row in others
        ]
    elif not found:
        lines.append(
            "No channel takes that yet. Ask the user where it goes, and offer to add it to the"
            " channels table."
        )
    return lines


# ---- meetings ----


def meetings(config: Config) -> list[str]:
    there = config.rows("meetings")
    if not there:
        return ["There are no meetings in the meetings table yet."]
    rows = [["Meeting", "With", "Project", "Prep", "Due"]]
    for row in there.values():
        people = names(config, "people", row.get("people", []))
        project = names(config, "projects", [row["project"]] if "project" in row else [])
        due = when(row) if "prep" in row else ""
        rows.append([row["name"], people, project, prep(row), due])
    return display.table(rows)


def meeting(config: Config, title: str, options: dict[str, Any]) -> list[str]:
    """What the one on that date needs, and by when."""
    on = a_date(options["on"])
    row = reference.meeting(config, title)
    if row is None:
        return [f"{one_line(title)} isn't in the meetings table, so what it needs isn't known."]
    lines = [f"{row['name']}, {shown(on)}" + (f": {row['text']}" if "text" in row else "")]
    if "people" in row:
        lines.append(f"- With: {names(config, 'people', row['people'])}")
    if "project" in row:
        lines.append(f"- Project: {names(config, 'projects', [row['project']])}")
    if "prep" not in row:
        return [*lines, "- It needs no prep."]
    passed = reference.before_meeting(config, row, on)
    lines.append(f"- Prep, due {shown(passed[-1].date)}: {prep(row)}")
    return [*lines, *holidays(config, passed)]


def prep(row: Row) -> str:
    minutes = f" ({row['prep_minutes']} min)" if "prep_minutes" in row else ""
    return row["prep"] + minutes if "prep" in row else "none"


def when(row: Row) -> str:
    before = row.get("prep_days", 1)
    return f"{before} working day{'s' * (before != 1)} before" if before else "the same day"
