"""Where things are: the plugin and the data folder."""

# ruff: noqa: PTH111, PTH112, PTH117 (see data_folder_problem)

from __future__ import annotations

import os
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
DEFAULT = Path.home() / ".local" / "share" / "worklog"


def data_folder() -> Path | None:
    """WORKLOG_HOME when it names an existing folder by its full path, else the default
    folder if it exists, else None. A WORKLOG_HOME that's set but unusable gives None
    rather than falling back, so a typo doesn't quietly send the log elsewhere."""
    if os.environ.get("WORKLOG_HOME"):
        if data_folder_problem():
            return None
        return Path(os.path.expanduser(os.environ["WORKLOG_HOME"]))
    return DEFAULT if os.path.isdir(DEFAULT) else None


def data_folder_problem() -> str:
    """Why there's no data folder, or "" when there is one. os.path is used because it
    never raises, where Path does for a folder it can't enter or a ~name it can't find."""
    setting = os.environ.get("WORKLOG_HOME")
    if not setting:
        if os.path.isdir(DEFAULT):
            return ""
        return f"WORKLOG_HOME isn't set and {DEFAULT} doesn't exist"
    path = os.path.expanduser(setting)
    if not os.path.isabs(path):
        return f"WORKLOG_HOME is {setting!r}, which isn't a full path"
    if not os.path.isdir(path):
        return f"WORKLOG_HOME is {setting}, which isn't a folder worklog can open"
    return ""
