"""Where things are: the plugin and the data folder."""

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
