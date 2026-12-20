"""Where things are: the plugin and the data folder."""

# ruff: noqa: PTH110, PTH111, PTH112, PTH117, PTH118 (see data_folder_problem)

from __future__ import annotations

import os
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
FORMAT = "format.json"  # what makes a folder a data folder; see data.py
DEFAULT = Path.home() / ".local" / "share" / "worklog"


def data_folder() -> Path | None:
    """WORKLOG_HOME when it names a data folder by its full path, else the default folder if
    it is one, else None. A WORKLOG_HOME that's set but unusable gives None rather than
    falling back, so a typo doesn't quietly send the log elsewhere."""
    if data_folder_problem():
        return None
    return Path(os.path.expanduser(os.environ.get("WORKLOG_HOME") or str(DEFAULT)))


def not_set_up() -> str:
    """The problem, when there's a folder in the right place that isn't a data folder."""
    path = os.path.expanduser(os.environ.get("WORKLOG_HOME") or str(DEFAULT))
    if os.path.isabs(path) and os.path.isdir(path):
        return data_folder_problem()
    return ""


def data_folder_problem() -> str:
    """Why there's no data folder, or "" when there is one. os.path is used because it
    never raises, where Path does for a folder it can't enter or a ~name it can't find."""
    setting = os.environ.get("WORKLOG_HOME")
    if not setting:
        if os.path.isdir(DEFAULT):
            return format_problem(str(DEFAULT))
        return f"WORKLOG_HOME isn't set and {DEFAULT} doesn't exist"
    path = os.path.expanduser(setting)
    if not os.path.isabs(path):
        return f"WORKLOG_HOME is {setting!r}, which isn't a full path"
    if not os.path.isdir(path):
        return f"WORKLOG_HOME is {setting}, which isn't a folder worklog can open"
    return format_problem(path)


def format_problem(path: str) -> str:
    """Without format.json it may be any folder, and worklog writes nothing in it."""
    if os.path.exists(os.path.join(path, FORMAT)):
        return ""
    if not os.access(path, os.R_OK | os.X_OK):
        return f"worklog isn't allowed to open {path}"
    return f"{path} isn't set up as a worklog folder: it has no {FORMAT}"
