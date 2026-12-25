"""Settings and tables, in layers: worklog's defaults, then add-ons, then the user.

Every layer has the same files, in the plugin's config/, an add-on's worklog/ and the data
folder, and holds only what it changes:

    settings.toml           name = value
    tables/<table>.toml     [row-id], then the fields to change; a new id adds a row

Any row can also have `on = false`, which turns it off, and `before = "<row-id>"`, which
moves it, since a table's order can matter. A mistake (a name that doesn't exist, the wrong
type) is listed in `problems` and what it would have changed stays as it was, so one typo
doesn't stop worklog. A misspelled skill or status is reported too, but the list it's in is
used as written. While an add-on that's listed is off, a name nobody knows may be that
add-on's, so it's listed in `waiting` instead.

A standard's text can use {statuses}, its `statuses` by name, and {name} for any number the
standard has. Two braces, {{name}}, stay as they are with one pair removed.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from worklog import addons, data, files, paths

# The skills a standard can name, besides those of the add-ons that are on.
SKILLS = {
    "daily-plan",
    "daily-wrap",
    "daily-standup",
    "weekly-wrap",
    "card-plan",
    "card-update",
    "meeting-prep",
    "meeting-debrief",
    "time-off",
    "deploy-prep",
    "deploy",
    "pr-review",
    "create-pr",
    "fix-findings",
    "report",
}


class Time(str):
    """A time of day, which TOML files have as text: "06:00"."""


TYPES = {"bool": bool, "int": int, "number": float, "text": str, "list": list, "time": Time}
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
MOST_WAIT = 250  # working days before a nudge, about a year
USER_ONLY = {"addons"}  # an add-on can't bring in others

# Each table's fields, the ones a new row must have first. Every row also has `on` and
# `before`. A standard can have numbers of its own besides these.
REQUIRED = {
    "standards": {"text": str},
    "statuses": {"name": str},
    "card-kinds": {"name": str, "text": str},
    "categories": {"text": str},
    "tags": {"text": str},
    "weekdays": {"starts": Time, "ends": Time},
    "day-kinds": {"text": str},
    "calendar": {"kind": str, "start_date": date},
    "wait-types": {"name": str, "text": str},
    "track-record": {"name": str, "text": str},
    "people": {"name": str, "text": str},
    "projects": {"name": str},
    "posts": {"name": str, "text": str},
    "channels": {"name": str},
    "meetings": {"name": str},
}
OPTIONAL = {
    "standards": {"skills": list, "statuses": list},
    "statuses": {"text": str, "comment": str, "gate": str},
    "card-kinds": {"needs": str, "done": str},
    "categories": {},
    "tags": {"computed": bool},
    "weekdays": {},
    "day-kinds": {"works": bool, "cards": bool, "releases": bool, "risky_releases": bool},
    "calendar": {"end_date": date, "start_time": Time, "end_time": Time},
    "wait-types": {"first_nudge": int, "later_nudges": int, "how": str},
    "track-record": {},
    "people": {"updates": str},
    "projects": {"text": str, "tell": list},
    "posts": {},
    "channels": {"text": str, "posts": list, "projects": list},
    "meetings": {
        "text": str,
        "people": list,
        "project": str,
        "prep": str,
        "prep_minutes": int,
        "prep_days": int,
    },
}
# The fields that name rows of another table, and that table. More than one can, as a list.
NAMES_ROWS = {
    ("projects", "tell"): "people",
    ("channels", "posts"): "posts",
    ("channels", "projects"): "projects",
    ("meetings", "people"): "people",
    ("meetings", "project"): "projects",
}
# The least and most a number can be. The waits' are working days before a nudge.
RANGES = {
    ("wait-types", "first_nudge"): (1, MOST_WAIT),
    ("wait-types", "later_nudges"): (1, MOST_WAIT),
    ("meetings", "prep_minutes"): (1, 480),
    ("meetings", "prep_days"): (0, 20),
}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
ROW_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
FIELD = re.compile(r"\{\{([\w-]+)\}\}|\{([\w-]+)\}")  # in a standard's text: {{kept}} or {filled}

Row = dict[str, Any]


@dataclass
class Setting:
    value: Any
    type: str
    description: str
    before: str = ""  # for a time: it has to be earlier than this
    has: str = ""  # for text: it has to have this in it, unless it's empty
    owner: str = "default"
    default: Any = field(init=False)

    def __post_init__(self) -> None:
        self.default = self.value

    def problem(self, value: Any) -> str:
        """What the value has to be, when it isn't."""
        kind = TYPES[self.type]
        if not fits(value, kind):
            wrong = True
        elif self.has:
            wrong = value != "" and self.has not in value
        else:
            wrong = bool(self.before) and value >= self.before
        if not wrong:
            return ""
        needs = f", before {self.before}" if self.before else ""
        return named(kind) + needs + (f" with {self.has} in it" if self.has else "")


@dataclass
class Config:
    settings: dict[str, Setting] = field(default_factory=dict)
    tables: dict[str, dict[str, Row]] = field(default_factory=dict)
    owners: dict[tuple[str, str], str] = field(default_factory=dict)  # who last changed a row
    sources: dict[tuple[str, str, str], Path] = field(default_factory=dict)  # and each field
    layers: list[tuple[str, Path]] = field(default_factory=list)  # add-ons, then the user
    addons: dict[str, Path | None] = field(default_factory=dict)  # None: off, or not known
    problems: list[str] = field(default_factory=list)
    waiting: list[str] = field(default_factory=list)  # for an add-on, or else typos
    addons_unknown: bool = False  # the list has a mistake, or couldn't be checked
    addons_checked: bool = True

    @property
    def missing_addons(self) -> bool:
        return self.addons_unknown or None in self.addons.values()

    def rows(self, table: str) -> dict[str, Row]:
        """The table's rows that are on, in order."""
        return {row_id: row for row_id, row in self.tables[table].items() if row["on"]}

    def standards(self, skill: str = "") -> list[str]:
        """The text of the standards that are on for `skill`, or of all that are on. One
        about statuses that aren't there is left out."""
        return [
            self.standard_text(row)
            for row in self.rows("standards").values()
            if (not skill or not row.get("skills") or skill in row["skills"])
            and not self.lacks_status(row)
        ]

    def standard_text(self, row: Row) -> str:
        def fill(match: re.Match[str]) -> str:
            kept, name = match.groups()
            if kept:
                return f"{{{kept}}}"
            value = self.status_names(row) if name == "statuses" else row.get(name)
            return match[0] if value in (None, "") else str(value)

        return FIELD.sub(fill, row["text"])

    def status_names(self, row: Row) -> str:
        """The standard's statuses that are on, as "In Progress or Review"."""
        on = self.rows("statuses")
        names = [on[status]["name"] for status in row.get("statuses", []) if status in on]
        return " or ".join(filter(None, [", ".join(names[:-1]), *names[-1:]]))

    def lacks_status(self, row: Row) -> bool:
        uses = "statuses" in row and "statuses" in fields_used(row["text"])
        return uses and not self.status_names(row)

    def unknown(self, message: str) -> None:
        """Something is named that isn't there: a mistake, unless an add-on isn't either."""
        (self.waiting if self.missing_addons else self.problems).append(message)


def load(found: dict[str, Path] | None = None) -> Config:
    """`found` is the add-ons to use, by id, for tests; normally the user's settings list
    them and Claude Code says which are on."""
    defaults = paths.PLUGIN_ROOT / "config"
    config = Config()
    config.settings = default_settings(config.problems)

    user = paths.data_folder()
    if user is None and (os.environ.get("WORKLOG_HOME") or paths.not_set_up()):
        config.problems.append(f"couldn't read the data folder ({paths.data_folder_problem()})")
        config.addons_unknown = True
    if user:
        try:
            data.check(user, "settings")
        except data.DataError as error:
            config.problems.append(str(error))
            config.addons_unknown = True
            user = None
    mine, names, mistakes = user_settings(user)
    config.problems += mistakes
    config.addons_unknown |= bool(mistakes) or not fits(mine.get("addons", []), list)
    if found is None:
        try:
            found = addons.for_session(names)
        except addons.AddonError as error:
            config.problems.append(f"couldn't check add-ons: {error}")
            config.addons_unknown, config.addons_checked = True, False
            found = {}
    config.addons = {name: found.get(name) for name in names}

    skills = set(SKILLS)
    plugins = [addon.split("@")[0] for addon in found]
    for addon, root in found.items():
        plugin = addon.split("@")[0]
        owner = f"the {plugin if plugins.count(plugin) == 1 else addon} add-on"
        unreadable: list[str] = []
        theirs = files.names(root / "skills", unreadable)
        if not theirs | files.names(root / "worklog", unreadable) and not unreadable:
            config.problems.append(f"{owner} has nothing in worklog/ or skills/ in {root}")
        config.problems += unreadable
        config.layers.append((owner, root / "worklog"))
        skills |= theirs
    if user:
        config.layers.append(("the user", user))

    for owner, folder in config.layers:
        is_user = owner == "the user"
        values = mine if is_user else parse(folder / "settings.toml", config.problems)
        change_settings(config, owner, folder / "settings.toml", values)
        check_names(config, folder)
    check_lunch(config)
    for table in REQUIRED:  # each in every layer before the next, which may need it
        config.tables[table] = {}
        for owner, folder in [("default", defaults), *config.layers]:
            change_table(config, owner, folder, table)
    check_standards(config, skills)
    check_names_rows(config)
    check_titles(config)
    check_day_starts(config)
    config.problems = list(dict.fromkeys(config.problems))  # one unreadable folder, said once
    return config


def default_settings(problems: list[str]) -> dict[str, Setting]:
    found = parse(paths.PLUGIN_ROOT / "config" / "settings.toml", problems)
    return {
        name: Setting(
            about["default"],
            about["type"],
            about["description"],
            about.get("before", ""),
            about.get("has", ""),
        )
        for name, about in found.items()
    }


def user_settings(folder: Path | None) -> tuple[dict[str, Any], list[str], list[str]]:
    """The user's settings.toml, the add-ons it lists, each once, and any mistake that
    leaves that list in doubt."""
    problems: list[str] = []
    if not folder:
        return {}, [], problems
    path = folder / "settings.toml"
    values = parse(path, problems)
    listed = values.get("addons", [])
    names = []
    for name in dict.fromkeys(listed) if fits(listed, list) else []:
        if addons.is_id(name):
            names.append(name)
        else:
            problems.append(f"{path}: the add-on {name!r} has to be written plugin@marketplace")
    return values, names, problems


def parse(path: Path, problems: list[str]) -> dict[str, Any]:
    try:
        return tomllib.loads(files.read(path, problems))
    except tomllib.TOMLDecodeError as error:
        problems.append(f"couldn't read {path} ({error})")
        return {}


def fits(value: Any, kind: type) -> bool:
    """Whether the value is of that type. A bool isn't a number, a date has no time, and lists
    hold text."""
    if kind is Time:
        return isinstance(value, str) and bool(TIME.fullmatch(value))
    if kind is list:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    if kind is float:  # a whole number is one too
        return type(value) in (int, float) and abs(value) < 1e15  # and so not nan
    return type(value) is kind


def named(kind: type) -> str:
    return {
        bool: "true or false",
        int: "a whole number",
        float: "a number",
        str: "text",
        list: "a list of text",
        Time: 'a time in quotes, such as "06:00"',
        date: "a date without quotes, such as 2027-01-31",
    }[kind]


def change_settings(config: Config, owner: str, path: Path, values: dict[str, Any]) -> None:
    for name, value in values.items():
        setting = config.settings.get(name)
        if not setting:
            hint = f" (a table's rows go in tables/{name}.toml)" if name in REQUIRED else ""
            config.problems.append(f"{path}: there's no setting called {name}{hint}")
        elif name in USER_ONLY and owner != "the user":
            config.problems.append(f"{path}: only the user can set {name}")
        elif needed := setting.problem(value):
            config.problems.append(f"{path}: {name} has to be {needed}")
        else:
            setting.value, setting.owner = value, owner


def change_table(config: Config, owner: str, folder: Path, table: str) -> None:
    path = folder / "tables" / f"{table}.toml"
    if path.name in files.names(path.parent, config.problems):
        change_rows(config, owner, path, table, parse(path, config.problems))


def check_names(config: Config, folder: Path) -> None:
    """Files that won't be used, since their name or place is wrong."""
    for name in sorted(files.names(folder, config.problems) & {f"{t}.toml" for t in REQUIRED}):
        config.problems.append(f"{folder / name} isn't used there; move it into tables/")
    there = files.names(folder / "tables", config.problems)
    for name in sorted(there - {f"{table}.toml" for table in REQUIRED}):
        if name.endswith(".toml"):
            path = folder / "tables" / name
            config.problems.append(f"{path}: there's no table called {name[:-5]}")


def change_rows(config: Config, owner: str, path: Path, table: str, rows: dict[str, Any]) -> None:
    current = config.tables[table]
    allowed = {"on": bool, "before": str, **REQUIRED[table], **OPTIONAL[table]}
    moves = {}
    for row_id, changes in rows.items():
        where = f"{path}: {row_id}"
        if not ROW_ID.fullmatch(row_id) or not isinstance(changes, dict):
            config.problems.append(
                f"{where} isn't a row; a row starts with [its-id], in lowercase with hyphens"
            )
            continue
        if table == "weekdays" and row_id not in WEEKDAYS:  # nor could an add-on bring it
            config.problems.append(f"{where} isn't a day of the week")
            continue
        old = current.get(row_id, {})
        missing = [name for name in REQUIRED[table] if name not in changes]
        if not old and missing:
            config.unknown(
                f"{where} isn't in the {table} table, and a new row needs {' and '.join(missing)}"
            )
            continue
        kinds = dict(allowed)
        if table == "standards":  # and the numbers its text uses
            new_text = changes.get("text")
            used = fields_used(new_text if isinstance(new_text, str) else old.get("text", ""))
            kinds.update({name: int for name in used if name not in allowed})
        good = {}
        for name, value in changes.items():
            if name not in kinds and table == "standards" and fits(value, int):
                config.unknown(f"{where} sets {name}, which its text doesn't use")
            elif name not in kinds:
                config.problems.append(f"{where} has no field called {name}")
            elif not fits(value, kinds[name]):
                config.problems.append(f"{where}: {name} has to be {named(kinds[name])}")
            elif (limits := RANGES.get((table, name))) and not limits[0] <= value <= limits[1]:
                config.problems.append(f"{where}: {name} has to be from {limits[0]} to {limits[1]}")
            else:
                good[name] = value
        if not old and not good.keys() >= REQUIRED[table].keys():
            continue  # a new row without what it needs, said above
        # Half a change would be a wrong day. The default hours always stay: they're checked last.
        if table in ("weekdays", "day-kinds", "calendar") and owner != "default":
            row = {**old, **good}
            if len(good) < len(changes):
                continue
            if table == "calendar" and row["kind"] not in config.tables["day-kinds"]:
                config.unknown(f"{where} has a kind that isn't there: {row['kind']}")
                continue
            if wrong := wrong_day(config, table, row):
                config.problems.append(f"{where} {wrong}")
                continue
        if "before" in good:
            moves[row_id] = good.pop("before")
        if good:
            current[row_id] = {"on": True, **old, **good}
            config.owners[table, row_id] = owner
            config.sources.update({(table, row_id, name): path for name in good})
    for row_id in move_rows(config, path, current, moves):
        config.owners[table, row_id] = owner


def move_rows(
    config: Config, path: Path, current: dict[str, Row], moves: dict[str, str]
) -> list[str]:
    """Make one file's moves, and give the rows moved. When a row goes before one that moves
    too, that one moves first, whichever the file has first."""
    moved = []
    waiting = dict(moves)
    while waiting:
        ready = [row_id for row_id, before in waiting.items() if before not in waiting]
        if not ready:
            config.problems.append(
                f"{path}: can't place {', '.join(waiting)}: `before` goes in a circle"
            )
            break
        for row_id in ready:
            before = waiting.pop(row_id)
            if before not in current:
                config.unknown(f"{path}: {row_id} can't go before {before}, which isn't there")
                continue
            row = current.pop(row_id)
            order = list(current.items())
            order.insert(list(current).index(before), (row_id, row))
            current.clear()
            current.update(order)
            moved.append(row_id)
    return moved


def fields_used(text: str) -> set[str]:
    """The fields a standard's text is filled in with."""
    return {name for _, name in FIELD.findall(text) if name}


def check_standards(config: Config, skills: set[str]) -> None:
    """What can only be checked once every layer is in."""
    for row_id, row in config.tables["standards"].items():

        def where(field: str, row_id: str = row_id) -> str:
            return f"{config.sources['standards', row_id, field]}: {row_id}"

        for name in sorted(fields_used(row["text"]) - row.keys()):
            config.problems.append(
                f"{where('text')} uses {{{name}}} in its text but doesn't set {name}"
                f" (for plain braces, write {{{{{name}}}}})"
            )
        for skill in row.get("skills", []):
            if skill not in skills:
                config.unknown(f"{where('skills')} names a skill that isn't there: {skill}")
        unknown = [s for s in row.get("statuses", []) if s not in config.tables["statuses"]]
        for status in unknown:
            config.unknown(f"{where('statuses')} names a status that isn't there: {status}")
        if row["on"] and config.lacks_status(row) and not unknown:
            config.problems.append(f"{where('statuses')} has no status that's on")


def check_names_rows(config: Config) -> None:
    """That each row a field names is there. One that's off is meant to be, except a person:
    they can't be told anything."""
    for (table, name), other in NAMES_ROWS.items():
        there = config.rows(other) if other == "people" else config.tables[other]
        for row_id, row in config.rows(table).items():
            named = row.get(name, [])
            for wanted in [named] if isinstance(named, str) else named:
                if wanted not in there:
                    where = f"{config.sources[table, row_id, name]}: {row_id}"
                    off = "is off" if wanted in config.tables[other] else "isn't there"
                    config.unknown(f"{where} names {wanted}, which {off} in the {other} table")
    tell = config.settings["tell"]
    for person in tell.value:
        if person not in config.rows("people"):
            off = "is off" if person in config.tables["people"] else "isn't there"
            config.unknown(
                f"the `tell` setting ({tell.owner}) names {person}, which {off} in the people table"
            )


def check_titles(config: Config) -> None:
    """That no two meetings have one title, which is how they're found."""
    first: dict[str, str] = {}
    for row_id, row in config.rows("meetings").items():
        same = first.setdefault(title_key(row["name"]), row_id)
        if same != row_id:
            where = f"{config.sources['meetings', row_id, 'name']}: {row_id}"
            config.problems.append(f"{where} has the same name as {same}, which is used")


def title_key(title: str) -> str:
    """A title however it's spaced or capitalized."""
    return " ".join(title.split()).casefold()


def wrong_day(config: Config, table: str, row: Row) -> str:
    """Why a weekday's or a date's row can't be right."""
    if table == "weekdays":
        return wrong_order(config, row["starts"], row["ends"])
    if table == "day-kinds":
        return ""
    if last_day(row) < row["start_date"]:
        return "ends before it starts"
    times = [row[name] for name in ("start_time", "end_time") if name in row]
    if times and config.tables["day-kinds"][row["kind"]].get("works", True):
        return "has times, which are only for being off"
    if times and last_day(row) != row["start_date"]:
        return "has times, which are only for one day"
    if len(times) == 2:
        return wrong_order(config, *times)
    # On its own, a time before the day begins is the next morning's: only for a late shift.
    begins = config.settings["day_starts"].value
    ends = config.tables["weekdays"][WEEKDAYS[row["start_date"].weekday()]]["ends"]
    if times and ends > begins and (times[0] < begins or row.get("end_time") == begins):
        return (
            f"has the time {times[0]}, before the day begins at {begins} (day_starts);"
            " for the whole day, leave the time out"
        )
    return ""


def last_day(row: Row) -> date:
    return row.get("end_date", row["start_date"])


def part_of_day(row: Row) -> bool:
    return "start_time" in row or "end_time" in row


def wrong_order(config: Config, start: str, end: str) -> str:
    """Why it can't go from one time to the other, in a day that begins at `day_starts`. An end
    then is the end of the day."""
    begins = config.settings["day_starts"].value
    if (start < begins, start) < (end <= begins, end):
        return ""
    return f"starts at {start} and ends at {end}, in a day that begins at {begins} (day_starts)"


def check_lunch(config: Config) -> None:
    lunch = [config.settings[name] for name in ("lunch_starts", "lunch_ends")]
    if wrong := wrong_order(config, *(setting.value for setting in lunch)):
        config.problems.append(f"settings.toml: lunch {wrong}")
        for setting in lunch:
            setting.value, setting.owner = setting.default, "default"


def check_day_starts(config: Config) -> None:
    """The default hours stay when `day_starts` is changed, and may no longer fit it."""
    wrong = [
        day
        for day, row in config.rows("weekdays").items()
        if config.owners["weekdays", day] == "default"
        and wrong_order(config, row["starts"], row["ends"])
    ]
    if wrong:
        begins = config.settings["day_starts"].value
        config.problems.append(
            f"settings.toml: day_starts is {begins}, after work starts on {', '.join(wrong)};"
            " change it, or those days' hours in tables/weekdays.toml"
        )
