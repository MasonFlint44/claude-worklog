"""Settings and tables, in layers: worklog's defaults, then add-ons, then the user.

Every layer has the same files, in the plugin's config/, an add-on's worklog/ and the data
folder, and holds only what it changes:

    settings.toml           name = value
    tables/<table>.toml     [row-id], then the fields to change; a new id adds a row

Any row can also have `on = false`, which turns it off, and `before = "<row-id>"`, which
moves it, since a table's order can matter. A mistake (a name that doesn't exist, the wrong
type) is listed in `problems` and what it would have changed stays as it was, so one typo
doesn't stop worklog.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from worklog import addons, files, paths

TYPES = {"bool": bool, "int": int, "text": str, "list": list}
USER_ONLY = {"addons"}  # an add-on can't bring in others

# Each table's fields, the ones a new row must have first. Every row also has `on` and
# `before`. A standard can have numbers of its own besides these.
REQUIRED = {
    "standards": {"text": str},
    "statuses": {"name": str},
    "card-kinds": {"name": str, "text": str},
    "categories": {"text": str},
    "tags": {"text": str},
}
OPTIONAL = {
    "standards": {"skills": list},
    "statuses": {"text": str, "comment": str, "gate": str, "wip": bool},
    "card-kinds": {"needs": str, "done": str},
    "categories": {},
    "tags": {"computed": bool},
}
ROW_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
NUMBER = re.compile(r"\{(\w+)\}")  # in a standard's text

Row = dict[str, Any]


@dataclass
class Setting:
    value: Any
    type: str
    description: str
    owner: str = "default"


@dataclass
class Config:
    settings: dict[str, Setting] = field(default_factory=dict)
    tables: dict[str, dict[str, Row]] = field(default_factory=dict)
    owners: dict[tuple[str, str], str] = field(default_factory=dict)  # who last changed a row
    layers: list[tuple[str, Path]] = field(default_factory=list)  # add-ons, then the user
    problems: list[str] = field(default_factory=list)
    missing_addons: bool = False  # one that's listed is off here, or couldn't be checked

    def rows(self, table: str) -> dict[str, Row]:
        """The table's rows that are on, in order."""
        return {row_id: row for row_id, row in self.tables[table].items() if row["on"]}

    def standards(self, skill: str = "") -> list[str]:
        """The text of the standards that are on for `skill`, or of all that are on."""
        return [
            standard_text(row)
            for row in self.rows("standards").values()
            if not skill or not row.get("skills") or skill in row["skills"]
        ]


def load(found: dict[str, Path] | None = None) -> Config:
    """`found` is the add-ons to use, by id, for tests; normally the user's settings list
    them and Claude Code says which are on."""
    config = Config()
    defaults = paths.PLUGIN_ROOT / "config"
    for name, about in parse(defaults / "settings.toml", config.problems).items():
        config.settings[name] = Setting(about["default"], about["type"], about["description"])

    user = paths.data_folder()
    if user is None and os.environ.get("WORKLOG_HOME"):
        config.problems.append(f"couldn't read the data folder ({paths.data_folder_problem()})")
    mine = parse(user / "settings.toml", config.problems) if user else {}
    if found is None:
        found = {}
        names = mine.get("addons", [])
        if fits(names, list):
            try:
                found = addons.for_session(names)
            except addons.AddonError as error:
                config.problems.append(f"couldn't check add-ons: {error}")
            config.missing_addons = len(found) < len(set(names))

    for addon, root in found.items():
        owner = f"the {addon.split('@')[0]} add-on"
        config.layers.append((owner, root / "worklog"))
    if user:
        config.layers.append(("the user", user))

    for table in REQUIRED:
        config.tables[table] = {}
    change_tables(config, "default", defaults)
    for owner, folder in config.layers:
        theirs = owner != "the user"
        values = parse(folder / "settings.toml", config.problems) if theirs else mine
        change_settings(config, owner, folder / "settings.toml", values)
        change_tables(config, owner, folder)
    check_numbers(config)
    return config


def parse(path: Path, problems: list[str]) -> dict[str, Any]:
    try:
        return tomllib.loads(files.read(path, problems))
    except tomllib.TOMLDecodeError as error:
        problems.append(f"couldn't read {path} ({error})")
        return {}


def fits(value: Any, kind: type) -> bool:
    """Whether the value is of that type. A bool isn't a number, and lists hold text."""
    if kind is list:
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    return type(value) is kind


def named(kind: type) -> str:
    return {bool: "true or false", int: "a whole number", str: "text", list: "a list of text"}[kind]


def change_settings(config: Config, owner: str, path: Path, values: dict[str, Any]) -> None:
    for name, value in values.items():
        setting = config.settings.get(name)
        if not setting:
            hint = f" (a table's rows go in tables/{name}.toml)" if name in REQUIRED else ""
            config.problems.append(f"{path}: there's no setting called {name}{hint}")
        elif name in USER_ONLY and owner != "the user":
            config.problems.append(f"{path}: only the user can set {name}")
        elif not fits(value, TYPES[setting.type]):
            config.problems.append(f"{path}: {name} has to be {named(TYPES[setting.type])}")
        else:
            setting.value, setting.owner = value, owner


def change_tables(config: Config, owner: str, folder: Path) -> None:
    try:
        there = {path.stem for path in (folder / "tables").iterdir() if path.suffix == ".toml"}
    except FileNotFoundError:
        return
    except OSError as error:
        config.problems.append(f"couldn't read {folder / 'tables'} ({error.strerror})")
        return
    for name in sorted(there - REQUIRED.keys()):
        path = folder / "tables" / f"{name}.toml"
        config.problems.append(f"{path}: there's no table called {name}")
    for table in REQUIRED:
        if table in there:
            path = folder / "tables" / f"{table}.toml"
            change_rows(config, owner, path, table, parse(path, config.problems))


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
        good = {}
        for name, value in changes.items():
            kind = allowed.get(name)
            if kind is None and table == "standards" and fits(value, int):
                kind = int  # check_numbers checks that the text uses it
            if kind is None:
                config.problems.append(f"{where} has no field called {name}")
            elif not fits(value, kind):
                config.problems.append(f"{where}: {name} has to be {named(kind)}")
            else:
                good[name] = value
        before = good.pop("before", None)
        missing = [name for name in REQUIRED[table] if name not in good]
        if row_id not in current and missing:
            if config.missing_addons:
                continue  # most likely a change to that add-on's row
            config.problems.append(
                f"{where} isn't in the {table} table, and a new row needs {' and '.join(missing)}"
            )
            continue
        current[row_id] = {"on": True, **current.get(row_id, {}), **good}
        config.owners[table, row_id] = owner
        if before is not None:
            moves[row_id] = before
    for row_id, before in moves.items():  # once every new row is in
        if before not in current or before == row_id:
            if config.missing_addons and before != row_id:
                continue
            config.problems.append(f"{path}: {row_id} can't go before {before}, which isn't there")
            continue
        row = current.pop(row_id)
        order = list(current.items())
        order.insert(list(current).index(before), (row_id, row))
        current.clear()
        current.update(order)


def check_numbers(config: Config) -> None:
    """A number the text doesn't use is most likely a typo for one it does."""
    known = {"on", "before", *REQUIRED["standards"], *OPTIONAL["standards"]}
    for row_id, row in config.tables["standards"].items():
        used = set(NUMBER.findall(row["text"]))
        numbers = {name for name in row if name not in known}
        for name in sorted(numbers - used):
            config.problems.append(f"standards: {row_id} sets {name}, which its text doesn't use")
        for name in sorted(used - numbers):
            config.problems.append(f"standards: {row_id} needs a number called {name}")


def standard_text(row: Row) -> str:
    return NUMBER.sub(lambda match: str(row.get(match[1], match[0])), row["text"])
