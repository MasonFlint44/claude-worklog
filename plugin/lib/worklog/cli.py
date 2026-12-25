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
worklog card list [--all]     the open cards, or every card
worklog card show CARD        where a card stands, and what happened to it, by number
worklog card add CARD TITLE [--kind KIND] [--project PROJECT]
worklog card edit CARD [--title TITLE] [--kind KIND] [--project PROJECT]
                              its project, by its id in the projects table; `none` clears it
worklog card start CARD
worklog card block CARD       something's in the way; needs --why
worklog card pause CARD --by WHO
                              set aside for now, which clears its due date; WHO decided it
                              (`user` for the user); needs --why
worklog card resume CARD      after either
worklog card due CARD DATE    or `none`, when a new date isn't known yet; a change needs --why
    --agreed, --not-agreed    with due and a new date: whether it was agreed
    --told DATE               with due and pause: when people heard, if that was another day
worklog card estimate CARD HOURS [--draft LOW/LIKELY/HIGH] [--left HOURS]
worklog card left CARD HOURS  the hours left
worklog card plan CARD [--start DATE] [--due DATE] [--deploy DATE] [--step "DATE WHAT"]...
                              what's planned; --due is a date not agreed yet, --step replaces
                              every step, and `none` clears any of them
worklog card note CARD TEXT   what's true of it now, in a line; `none` clears it
worklog card close CARD [--dropped]
worklog card reopen CARD      needs --why
worklog card undo CARD N      take back event N, recorded by mistake; needs --why
    --on DATE                 with any of these: the day it happened, if not today
    --why REASON              with any of these
worklog wait add WHO WHAT     something someone else owes the user, asked today or --on DATE
    --ask-by DATE             or not asked yet: the day to ask by
    --type TYPE               a wait-types row, which says when to nudge; `other` without it
    --by DATE                 when to nudge instead; with asked and nudged too
    --card CARD, --pr OWNER/REPO#N, --where PLACE, --then NEXT
                              what it's for, where it was asked (a link, a channel), and what
                              to do with the answer
worklog wait asked N          the question went out [--where PLACE]
worklog wait nudged N         a nudge went out
worklog wait by N DATE        when to nudge or ask instead; a later date needs --why, and
                              `none` goes back to the type's
worklog wait close N OUTCOME  answered, or no longer needed
worklog wait edit N           --who, --what and the options of add but dates; `none` clears one
worklog action add WHAT DATE  something the user does by that date [--card CARD]
    --repeat HOW              week, month or year, or a number of them (2 weeks), or the first
                              or last working day of each month
worklog action move N DATE    needs --why
worklog action done N         one that repeats gets its next date
worklog action skip N         this once, when it repeats; needs --why
worklog action drop N         for good; needs --why
worklog action edit N         --what, --card, --repeat; `none` clears one
worklog follow-ups            the waits and action items due by today, and what to do about them
    --open, --all             every open one, or every one
worklog follow-ups show N     one of them, and what happened to it, by number
worklog follow-ups undo N E   take back its event E, recorded by mistake; needs --why
    --on DATE, --why REASON   with any that records something, as for cards
worklog decision list [--all] the decisions in force, or every one
worklog decision add TEXT --by WHO
                              WHO made it (`user` for the user); look in the list first, since
                              one that replaces another is a change to it
    --until END               a date, that day included; a card in worklog, until it's closed;
                              or what has to happen
    --card CARD, --link URL   with add and change
worklog decision change N TEXT --by WHO
                              what was decided instead; the options of add. The card and link
                              stay if not given; it has its own --why and --until
worklog decision end N        it no longer applies; needs --why
worklog lesson list [--general] [--to-share]
worklog lesson add TEXT --happened WHAT
                              what was learned, and from what; --general instead for a
                              principle, which needs no incident
    --changed WHAT            what's different now because of it: a test, an alert, a rule
    --share WHERE             where it's still to be shared; can be given more than once
    --card CARD, --link URL
worklog lesson shared N WHERE
worklog track-record list [--type TYPE] [--from DATE] [--to DATE]
worklog track-record add TYPE TEXT [--link URL] [--card CARD]
                              one line on what the user's work amounted to, good or bad; the
                              types are the track-record table
worklog one-on-one list [--with WHO]
worklog one-on-one add WHO LINE...
                              what was said, a line for each thing
worklog one-on-one note N LINE...
                              more of it
worklog decision edit N       correct what it says: --text, --by, --reason (why it was decided),
                              --until, --card, --link; `none` clears any but the first two. For
                              a wrong day, undo it and add it again
worklog lesson edit N         the same: --text, --general or --not-general, and the other options
                              of add; --share replaces every place
worklog track-record edit N   the same: --text, --type, --card, --link
worklog decision show N       one of them, and what happened to it, by number
worklog decision undo N E     take back its event E, recorded by mistake; needs --why
                              both also for lesson, track-record and one-on-one
    --why REASON              with any that records something
    --on DATE                 with those too, except edit, which has no date
worklog board                 the board as last read, and how to read it
worklog board show CARD       one card on it, and as of when
worklog board save            keep what was just read from the board, in place of the last
                              read: JSON on stdin, a list with each card's `card`, `title`,
                              `status` and `due` (YYYY-MM-DD, or null without one)
worklog board card CARD [--status STATUS] [--due DATE] [--title TITLE]
                              what one card says now, after a change to it or reading it
                              again; `--due none` when it has none
worklog project list          the projects, who hears about their dates, and if they have notes
worklog project show PROJECT  one of them: who to tell, its channels, meetings and open cards
worklog project notes PROJECT the file with its notes, made if there's none, to read or change
worklog channels [POST]       the channels, or where a kind of post goes (posts table)
    --project PROJECT         for that project
    --card CARD               for that card's project
worklog meetings              the recurring meetings and what each needs
worklog meetings TITLE --on DATE
                              what the one on that date needs, and when its prep is due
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
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from worklog import (
    addons,
    board_commands,
    card_commands,
    clock,
    config,
    data,
    dates,
    days,
    events,
    follow_up_commands,
    guide,
    paths,
    plans,
    record_commands,
    recording,
    reference_commands,
    sync,
)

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
    settings = config.load()
    try:
        lines = dates.answer(settings, args)
    except days.DatesError as error:
        print(f"worklog: {error}", file=sys.stderr)
        print_problems(settings)  # one may be why
        return 1
    if lines is None:
        return usage()
    print("\n".join(lines))
    print_problems(settings)
    return 0


Answer = Callable[[Path, config.Config, list[str], list[str]], list[str] | None]


def run_records(answer: Answer, args: list[str]) -> int:
    """A command that records or shows something in the data folder."""
    root = paths.data_folder()
    if root is None:
        return no_data_folder()
    settings, problems = config.load(), []
    try:
        lines = answer(root, settings, args, problems)
    except (events.EventError, days.DatesError, data.DataError, OSError) as error:
        print(f"worklog: {error}", file=sys.stderr)
        print_problems(settings)
        return 1
    if lines is None:
        return usage()
    print("\n".join(lines))
    for problem in problems:
        print(f"worklog: {problem}", file=sys.stderr)
    print_problems(settings)
    return 1 if problems else 0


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
    elif command == ["card"]:
        return run_records(card_commands.answer, argv[1:])
    elif command and command[0] in follow_up_commands.COMMANDS:
        return run_records(follow_up_commands.answer, argv)
    elif command and command[0] in record_commands.COMMANDS:
        return run_records(record_commands.answer, argv)
    elif command and command[0] in reference_commands.COMMANDS:
        return run_records(reference_commands.answer, argv)
    elif command == ["board"]:
        return run_records(board_commands.answer, argv[1:])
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
