"""The `worklog` command: what Claude and the hooks run.

worklog version               the plugin's version
worklog where                 the data folder, or why there's none
worklog addons                the add-ons on in this session, and their folders
worklog hook session-start    the text Claude gets at session start and after compaction
"""

from __future__ import annotations

import json
import sys

from worklog import addons, paths

# Hooks' text is capped at 10,000 characters, past which Claude sees only a short preview
# and a file path. Worklog runs in every session, so its own budget is far smaller.
SESSION_TEXT_BUDGET = 2_000


def version() -> str:
    manifest = paths.PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
    return json.loads(manifest.read_text())["version"]


def session_text() -> str:
    """Nothing without a data folder: worklog does nothing until it has one."""
    folder = paths.data_folder()
    if folder is None:
        return ""
    # Add-ons aren't named here: their hooks run alongside this one, so this session's
    # records may not exist yet. Waiting for the add-ons settings list comes with settings.
    text = f"worklog {version()} is keeping a work log in {folder}."
    if len(text) > SESSION_TEXT_BUDGET:
        raise ValueError(f"session-start text is {len(text)} characters, over its budget")
    return text


def main(argv: list[str]) -> int:
    command = argv[:2] if argv[:1] == ["hook"] else argv[:1]
    if command == ["version"]:
        print(version())
    elif command == ["where"]:
        folder = paths.data_folder()
        if folder is None:
            print(f"no data folder: WORKLOG_HOME isn't set and {paths.DEFAULT} doesn't exist")
            return 1
        print(folder)
    elif command == ["addons"]:
        for name, root in sorted(addons.found().items()):
            print(f"{name}\t{root}")
    elif command == ["hook", "session-start"]:
        sys.stdin.read()  # the event, unused so far
        addons.prune()
        text = session_text()
        if text:
            print(text)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0
