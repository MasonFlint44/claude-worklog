"""Where things are: the plugin, the data folder, and this machine's state."""

from __future__ import annotations

import os
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
DEFAULT = Path.home() / ".local" / "share" / "worklog"


def data_folder() -> Path | None:
    """WORKLOG_HOME when set, else the default folder if it exists, else None."""
    setting = os.environ.get("WORKLOG_HOME")
    if setting:
        return Path(setting).expanduser()
    return DEFAULT if DEFAULT.is_dir() else None


def state_folder() -> Path:
    """This machine's state, kept out of the data folder: plugin folders change with every
    update and differ between machines."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "worklog"
