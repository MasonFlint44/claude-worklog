"""The `worklog` command: what Claude and the hooks run.

worklog version               the plugin's version
worklog where                 the data folder, or why there's none
worklog addons                the add-ons in settings, and the folder of each that's on
worklog settings list         every setting and table row, and who set it
worklog settings get NAME     one setting, table, row (table.row) or field (table.row.field)
worklog guide [SKILL]         the ground rules, standards and extra instructions for a skill
worklog hook session-start    the text Claude gets at session start and after compaction
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from worklog import addons, config, guide, paths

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
    if not text:
        return
    print(text)
    # After the text, so a failed lookup doesn't cost the session its line. Skills look
    # add-ons up themselves when this leaves no answer.
    addons.pass_to_session(config.user_settings(paths.data_folder())[1])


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


def run_addons() -> int:
    """Fails when the list has a mistake or couldn't be checked, so that never looks like
    having no add-ons."""
    settings = config.load()
    unknown = "off here, or not installed" if settings.addons_checked else "couldn't check"
    for name, folder in settings.addons.items():
        print(f"{name}\t{folder or unknown}")
    print_problems(settings)
    return 2 if settings.addons_unknown else 0


def show_settings(name: str = "") -> int:
    """Problems go to stderr, after the values, which are still the ones in use."""
    settings = config.load()
    lines = one_setting(settings, name) if name else all_settings(settings)
    if lines is None:
        print(f"worklog: {name} isn't there, or isn't set", file=sys.stderr)
    else:
        print("\n".join(lines))
    print_problems(settings)
    return 1 if lines is None else 0


def print_problems(settings: config.Config) -> None:
    for problem in settings.problems:
        print(f"worklog: {problem}", file=sys.stderr)


def all_settings(settings: config.Config) -> list[str]:
    lines = ["# Settings"]
    for name, setting in settings.settings.items():
        lines.append(f"{name} = {shown(setting.value)}  ({setting.owner}) {setting.description}")
    for table, rows in settings.tables.items():
        lines += ["", f"# {table}"]
        for row_id, row in rows.items():
            off = "" if row["on"] else "off, "
            if table == "standards" and row["on"] and settings.lacks_status(row):
                off = "not in use, "
            about = settings.standard_text(row) if table == "standards" else row.get("text", "")
            label = ": ".join(part for part in (row.get("name"), about) if part)
            lines.append(f"{row_id}  ({off}{settings.owners[table, row_id]}) {label}")
    off = [name for name, folder in settings.addons.items() if not folder]
    if off or settings.waiting:
        why = "off or not installed" if settings.addons_checked else "that couldn't be checked"
        lines += ["", f"# Not in use: for an add-on {why}, or a typo"]
        lines += [*off, *settings.waiting]
    return lines


def one_setting(settings: config.Config, name: str) -> list[str] | None:
    if name in settings.settings:
        return [shown(settings.settings[name].value)]
    table, _, rest = name.partition(".")
    row_id, _, wanted = rest.partition(".")
    rows = settings.tables.get(table, {})
    if wanted:
        row = rows.get(row_id, {})
        return [shown(row[wanted])] if wanted in row else None
    if row_id:
        rows = {row_id: rows[row_id]} if row_id in rows else {}
    lines = []
    for key, row in rows.items():
        lines += [f"[{key}]", *(f"{field} = {shown(value)}" for field, value in row.items()), ""]
    return lines[:-1] or None


def shown(value: Any) -> str:
    """As TOML writes it, which for these types is how JSON does."""
    return json.dumps(value, ensure_ascii=False)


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
    elif argv == ["addons"]:
        return run_addons()
    elif argv == ["settings", "list"]:
        return show_settings()
    elif argv[:2] == ["settings", "get"] and len(argv) == 3:
        return show_settings(argv[2])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0
