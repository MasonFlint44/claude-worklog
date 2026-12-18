"""Where things are: the plugin and the data folder."""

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
        return None if data_folder_problem() else Path(os.environ["WORKLOG_HOME"]).expanduser()
    return DEFAULT if DEFAULT.is_dir() else None


def data_folder_problem() -> str:
    """Why there's no data folder, or "" when there is one."""
    setting = os.environ.get("WORKLOG_HOME")
    if not setting:
        return "" if DEFAULT.is_dir() else f"WORKLOG_HOME isn't set and {DEFAULT} doesn't exist"
    path = Path(setting).expanduser()
    if not path.is_absolute():
        return f"WORKLOG_HOME is {setting!r}, which isn't a full path"
    if not path.is_dir():
        return f"WORKLOG_HOME is {setting}, which isn't a folder"
    return ""
