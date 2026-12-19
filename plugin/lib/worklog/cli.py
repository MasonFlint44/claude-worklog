"""The `worklog` command: what Claude and the hooks run.

worklog version               the plugin's version
worklog where                 the data folder, or why there's none
worklog addons NAME...        which of these add-ons are on here, and their folders
worklog guide [SKILL]         the ground rules, and extra instructions for the skill
worklog hook session-start    the text Claude gets at session start and after compaction
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

from worklog import addons, guide, paths

# Hooks' text is capped at 10,000 characters, past which Claude sees only a short preview
# and a file path. Worklog runs in every session, so its own budget is far smaller.
SESSION_TEXT_BUDGET = 2_000
HOOK_ERRORS = "hook-errors.log"  # in $CLAUDE_PLUGIN_DATA, for doctor to report
HOOK_ERRORS_MAX = 100_000  # bytes; past this the log starts over


def version() -> str:
    manifest = paths.PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
    return json.loads(manifest.read_text())["version"]


def session_text() -> str:
    """Nothing without a data folder: worklog does nothing until it has one."""
    folder = paths.data_folder()
    if folder is None:
        return ""
    text = f"worklog {version()} is keeping a work log in {folder}."
    return text[:SESSION_TEXT_BUDGET]


def hook_session_start() -> None:
    sys.stdin.read()  # the event, unused so far
    text = session_text()
    if text:
        print(text)


HOOKS = {"session-start": hook_session_start}


def run_hook(name: str) -> int:
    """A hook runs in every session, and Claude Code shows a failed one only in verbose
    mode (and treats exit 2 as blocking), so a failure is logged for doctor and the hook
    exits 0, adding nothing. bin/worklog and main.py log the same way before this runs."""
    try:
        if name not in HOOKS:
            raise LookupError(f"no hook named {name!r}")
        HOOKS[name]()
    except Exception:
        log_hook_error(name, traceback.format_exc())
    return 0


def log_hook_error(name: str, details: str) -> None:
    print(f"worklog: the {name} hook failed:\n{details}", file=sys.stderr)
    folder = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not folder:
        return
    try:
        log = Path(folder) / HOOK_ERRORS
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.is_file() and log.stat().st_size > HOOK_ERRORS_MAX:
            log.unlink()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with log.open("a") as out:
            out.write(f"{stamp} {name} {version_or_unknown()}\n{details}\n")
    except OSError:
        pass  # nowhere to record it; stderr has it


def version_or_unknown() -> str:
    try:
        return version()
    except Exception:
        return "unknown"


def run_guide(skill: str) -> int:
    """Skills run this as they load, and a command that fails there stops the whole skill
    with a shell error, so a failure is said in the text instead. bin/worklog and main.py
    do the same before this runs."""
    try:
        print(guide.text(skill))
    except Exception as error:
        print(
            f"worklog: couldn't load the ground rules: {type(error).__name__}: {error}\n"
            "Tell the user, and stop here until it's fixed."
        )
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["hook"]:
        return run_hook(argv[1] if len(argv) > 1 else "unnamed")
    if argv[:1] == ["guide"]:
        return run_guide(argv[1] if len(argv) > 1 else "")
    command = argv[:1]
    if command == ["version"]:
        print(version())
    elif command == ["where"]:
        folder = paths.data_folder()
        if folder is None:
            print(f"worklog: no data folder: {paths.data_folder_problem()}", file=sys.stderr)
            return 1
        print(folder)
    elif command == ["addons"]:
        try:
            found = addons.found(argv[1:])
        except addons.AddonError as error:
            print(f"worklog: couldn't check add-ons: {error}", file=sys.stderr)
            return 2
        for name, root in sorted(found.items()):
            print(f"{name}\t{root}")
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0
