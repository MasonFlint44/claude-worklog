"""The `worklog` command: what Claude and the hooks run.

worklog version               the plugin's version
worklog where                 the data folder, or why there's none
worklog plan [DAY]            the day's plan (YYYY-MM-DD; today without it) and what changed
worklog dates [on DATE]       whether it's a working day, its hours and what it rules out
worklog dates add DATE N      the Nth working day after DATE, or before it with -N
worklog dates count FROM TO   the working days after FROM, through TO
    --cards                   with add and count: only days with card work
worklog dates release [DATE]  the first day from DATE (today without it) to release on
    --risky                   for a change that isn't low-risk
worklog sync [MESSAGE]        commit what changed in the data folder
    --push                    and push it, if there's a remote
    --if-due                  only if the last sync was `sync_minutes` ago
worklog addons                the add-ons in settings, and the folder of each that's on
worklog settings list         every setting and table row, and who set it
worklog settings get NAME     one setting, table, row (table.row) or field (table.row.field)
worklog guide [SKILL]         the ground rules, standards and extra instructions for a skill
worklog hook session-start    the text Claude gets at session start and after compaction
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
import traceback
from datetime import date, datetime
from pathlib import Path
from typing import Any

from worklog import addons, clock, config, data, days, guide, paths, plans, recording, sync

# Hooks' text is capped at 10,000 characters, past which Claude sees only a short preview
# and a file path. Worklog runs in every session, so its own budget is far smaller.
SESSION_TEXT_BUDGET = 2_000
HOOK_ERRORS = "hook-errors.log"  # in $CLAUDE_PLUGIN_DATA, for doctor to report
HOOK_ERRORS_MAX = 100_000  # bytes; past this the log starts over


def version() -> str:
    manifest = paths.PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
    return json.loads(manifest.read_text())["version"]


def session_text() -> str:
    """Nothing without a data folder: worklog does nothing until it has one. But a log that
    looks set up and isn't being kept is said, or it would be noticed days later."""
    folder = paths.data_folder()
    if folder is None:
        problem = paths.not_set_up()
        text = f"worklog {version()} isn't keeping a log: {problem}. Tell the user." * bool(problem)
        return text[:SESSION_TEXT_BUDGET]
    try:
        record = recording.load(folder)
    except data.DataError as error:
        return f"worklog {version()}: {error}. Tell the user."[:SESSION_TEXT_BUDGET]
    text = f"worklog {version()} is keeping a work log in {folder}."
    if not record.on:
        text = f"worklog {version()} has its log in {folder}, with recording turned off."
    problems = data.problems(folder)
    problems += [
        f"the ignored folder {path} doesn't exist, so it may be misspelled"
        for path in record.ignored
        if not os.path.isdir(path)  # noqa: PTH112 (it never raises)
    ]
    problems += [
        f"recording.toml has {name!r}, which this version doesn't know, so it may be misspelled"
        for name in sorted(record.unknown)
    ]
    problems += filter(None, [sync.trouble(folder)])
    if problems:
        text += f" Tell the user: {'; '.join(problems)}."
    return text[:SESSION_TEXT_BUDGET]


def hook_session_start() -> None:
    sys.stdin.read()  # the event, unused so far
    text = session_text()
    if not text:
        return
    print(text)
    # After the text, so a failed lookup doesn't cost the session its line. Skills look
    # add-ons up themselves when this leaves no answer.
    folder = paths.data_folder()
    try:
        if folder:
            data.check(folder, "settings")
    except data.DataError:
        return  # which add-ons the user has can't be told
    addons.pass_to_session(config.user_settings(folder)[1])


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


def today() -> date:
    """The workday it is now."""
    settings = config.load()
    print_problems(settings)
    return clock.workday(clock.now(), settings.settings["day_starts"].value)


def show_plan(day: str = "") -> int:
    """The plan as it stands, as a table, with what changed once the day was going."""
    root = paths.data_folder()
    if root is None:
        return no_data_folder()
    problems: list[str] = []
    try:
        when = date.fromisoformat(day) if day else today()
        with data.locked(root):  # so a migration can't move the file first
            plan = plans.read(root, when, problems)
    except (ValueError, OSError, data.DataError) as error:
        print(f"worklog: {error}", file=sys.stderr)
        return 1
    if plan.history:
        print("\n".join(plan_table(plan)))
    elif not problems:
        print(f"There's no plan for {when}.")
    for problem in problems:
        print(f"worklog: {problem}", file=sys.stderr)
    return 1 if problems else 0


def plan_table(plan: plans.Plan) -> list[str]:
    changes = plan.changes()
    names = ["#", "Time", "What", "Category", "Card", "Focus", *(["Changed"] if changes else [])]
    rows = [(number, block) for number, block in plan.now().items()]
    rows += [(c.block, c.old) for c in changes if c.old and not c.new]
    lines = [names, ["---"] * len(names)]
    for number, block in sorted(rows, key=lambda row: (row[1].start, row[0])):
        cells = [str(number), span(block), block.what, block.category or "", block.card or ""]
        cells.append("yes" if block.focus else "")
        if changes:
            cells.append("; ".join(said(c) for c in changes if c.block == number))
        lines.append([cell.replace("|", "\\|").replace("\n", " ") for cell in cells])
    return [f"| {' | '.join(cells)} |" for cells in lines]


def span(block: plans.Block) -> str:
    return f"{here(block.start)}–{here(block.end)}"


def here(moment: datetime) -> str:
    """In the time zone the user is in now, so a day with travel in it reads as one."""
    return f"{moment.astimezone():%H:%M}"


def said(change: plans.Change) -> str:
    at = here(change.time)
    if not change.old:
        return f"added {at}"
    if not change.new:
        return f"dropped {at}"
    moved = (change.old.start, change.old.end) != (change.new.start, change.new.end)
    return f"changed {at}" + (f", was {span(change.old)}" if moved else "")


def run_dates(args: list[str]) -> int:
    options = {"--cards", "--risky"} & set(args)
    command, *given = [arg for arg in args if arg not in options] or ["on"]
    allowed = {"add": {"--cards"}, "count": {"--cards"}, "release": {"--risky"}}
    if options - allowed.get(command, set()):
        return usage()
    settings = config.load()
    limit, kind = "works", "working days"
    if "--cards" in options:
        limit, kind = "cards", "days with card work"
    try:
        match command, [a_date(text) for text in given[:1]], given[1:]:
            case "on", start, []:
                day = days.on(settings, *(start or [a_date()]))
                passed, lines = [day], about_day(settings, day)
            case "add", [start], [count]:
                number = a_number(count)
                passed = days.add(settings, start, number, limit)
                way = "before" if number < 0 else "after"
                lines = [f"{a_day(passed[-1].date)} ({kind} {way} {a_day(start)}: {abs(number)})"]
            case "count", [start], [end]:
                passed = days.through(settings, start, a_date(end))
                number = sum(getattr(day, limit) for day in passed)
                lines = [f"{number} ({kind} after {a_day(start)}, through {a_day(a_date(end))})"]
            case "release", start, []:
                limit = "risky_releases" if "--risky" in options else "releases"
                passed = days.release(settings, *(start or [a_date()]), limit)
                lines = [f"{a_day(passed[-1].date)} (the first day to release on)"]
            case _:
                return usage()
    except (ValueError, days.DatesError) as error:
        print(f"worklog: {error}", file=sys.stderr)
        return 1
    if command != "on":
        for row_id, dates in days.left_out(settings, passed, limit).items():
            ends = sorted({min(dates), max(dates)})
            lines.append(f"- left out: {row_id}, {' to '.join(a_day(day) for day in ends)}")
    if command == "release" and not passed[-1].risky_releases:
        lines.append("Only low-risk changes can go out then; `--risky` is for the rest.")
    lines += not_counted(settings)
    last = days.last_holiday(settings)
    if last is None:
        lines.append("There are no holidays in the calendar, so none were taken into account.")
    elif any(day.date > last for day in passed):
        lines.append(f"The calendar's last holiday is {a_day(last)}; later ones may be missing.")
    print("\n".join(lines))
    print_problems(settings)
    return 0


def not_counted(settings: config.Config) -> list[str]:
    """What an add-on would bring if it were on, since a date without it can be wrong."""
    if not settings.missing_addons:
        return []
    off = ", ".join(name for name, folder in settings.addons.items() if not folder)
    lines = [f"Any dates from add-ons that aren't on here weren't counted: {off or 'unknown'}."]
    return lines + [f"- {line}" for line in settings.waiting if "calendar.toml: " in line]


def a_date(text: str = "") -> date:
    """A date on the calendar; today, when there's none."""
    try:
        return date.fromisoformat(text) if text else clock.now().date()
    except ValueError:
        raise ValueError(f"{text!r} isn't a date, such as 2027-01-31") from None


def a_number(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise ValueError(f"{text!r} isn't a number of days") from None


def a_day(day: date) -> str:
    return f"{day:%a %Y-%m-%d}"


def about_day(settings: config.Config, day: days.Day) -> list[str]:
    about = f"{a_day(day.date)}: not a working day."
    if day.works:
        hours = " and ".join(f"{start:%H:%M}–{end:%H:%M}" for start, end in day.hours)
        lunch = [settings.settings[name].value for name in ("lunch_starts", "lunch_ends")]
        at = clock.at(day.date, lunch[0], settings.settings["day_starts"].value)
        if any(start <= at < end for start, end in day.hours):
            hours += f", lunch {'–'.join(lunch)}"
        about = f"{a_day(day.date)}: a working day, {hours}."
        about += " No card work." * (not day.cards)
        if not day.risky_releases:
            about += " Only low-risk releases." if day.releases else " No releases."
    lines = [about]
    for row_id in day.dates:
        row = settings.tables["calendar"][row_id]
        times = "".join(f", {name} {row[name]}" for name in ("from", "until") if name in row)
        text = settings.tables["day-kinds"][row["kind"]]["text"]
        lines.append(f"- {row_id} ({row['kind']}{times}): {text}")
    return lines


def usage() -> int:
    print(__doc__, file=sys.stderr)
    return 2


def run_sync(args: list[str]) -> int:
    root = paths.data_folder()
    if root is None:
        return no_data_folder()
    push, if_due = "--push" in args, "--if-due" in args
    message = " ".join(arg for arg in args if arg not in ("--push", "--if-due"))
    if message.startswith("-"):
        return usage()
    # Python's own way with these would leave git running, with the locks let go.
    before = {
        number: signal.signal(number, lambda which, _: sys.exit(128 + which))
        for number in (signal.SIGTERM, signal.SIGHUP)
        if signal.getsignal(number) == signal.SIG_DFL  # not ignored, as under nohup
    }
    try:
        if not if_due:
            print(sync.run(root, message, push=push))
        elif sync.due(root, config.load().settings["sync_minutes"].value):
            print(sync.run(root, message, push=push, wait=0))
    except (OSError, data.DataError, sync.SyncError) as error:
        if if_due and isinstance(error, data.LockedError):
            return 0  # another sync or a migration is at it
        print(f"worklog: couldn't sync: {error}", file=sys.stderr)
        return 1
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
    return 0


def no_data_folder() -> int:
    print(f"worklog: no data folder: {paths.data_folder_problem()}", file=sys.stderr)
    return 1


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
            label = label or ", ".join(f"{k} {v}" for k, v in row.items() if k != "on")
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
    """As TOML writes it, which is how JSON does, except for a date."""
    return str(value) if isinstance(value, date) else json.dumps(value, ensure_ascii=False)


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
            return no_data_folder()
        print(folder)
    elif command == ["plan"] and len(argv) <= 2:
        return show_plan(*argv[1:])
    elif command == ["dates"]:
        return run_dates(argv[1:])
    elif command == ["sync"]:
        return run_sync(argv[1:])
    elif argv == ["addons"]:
        return run_addons()
    elif argv == ["settings", "list"]:
        return show_settings()
    elif argv[:2] == ["settings", "get"] and len(argv) == 3:
        return show_settings(argv[2])
    else:
        return usage()
    return 0
