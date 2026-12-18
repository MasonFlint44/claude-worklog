"""Add-ons on this machine.

A plugin's folder changes with every update, so each add-on's own SessionStart hook writes
its current folder to `<state>/addons/<name>`. The hook doesn't call worklog: a plugin's
bin/ isn't on PATH for another plugin's hooks. An add-on's hooks.json:

    {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command":
      "d=\\"${XDG_STATE_HOME:-$HOME/.local/state}/worklog/addons\\"; mkdir -p \\"$d\\" &&
       printf '%s\\\\n' \\"$CLAUDE_PLUGIN_ROOT\\" > \\"$d/<name>\\""}]}]}}

Hooks run at once, so in a session right after an update worklog may read the old folder;
one whose folder is gone is skipped until its hook has run.
"""

from __future__ import annotations

from pathlib import Path

from worklog import paths


def found() -> dict[str, Path]:
    """Each recorded add-on whose folder still exists, by name."""
    folder = paths.state_folder() / "addons"
    if not folder.is_dir():
        return {}
    result = {}
    for entry in folder.iterdir():
        root = Path(entry.read_text().strip())
        if entry.is_file() and (root / ".claude-plugin" / "plugin.json").is_file():
            result[entry.name] = root
    return result
