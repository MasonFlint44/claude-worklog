#!/usr/bin/env python3
"""Make a data folder for an invented person, for tests and evals.

    scripts/sample_data.py FOLDER [TODAY]

It's written through worklog's own code, so it's always in the current format, and it's the
same every time for the same TODAY (YYYY-MM-DD). Each pull request that adds a store adds
to it. Made up for it: the cards EX-12, EX-15 and EX-20, and the folders ~/git/app and
~/git/site. Robin and Sam are made up too.
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin" / "lib"))

from worklog import (
    board,
    cards,
    clock,
    config,
    data,
    entries,
    follow_ups,
    plans,
    records,
    reference,
)

DAY_STARTS = "04:00"
DAYS = 5  # workdays before today, today included
APP, SITE = "~/git/app", "~/git/site"
MORNING, REVIEWS = "sample-morning", "sample-reviews"  # session ids

PLAN = [
    {"start": "09:30", "end": "09:45", "what": "Team sync", "category": "meetings"},
    {
        "start": "10:00",
        "end": "12:00",
        "what": "Retry logic",
        "category": "work",
        "card": "EX-12",
        "focus": True,
    },
    {"start": "12:00", "end": "12:30", "what": "Lunch", "category": "break"},
    {"start": "13:00", "end": "14:00", "what": "Review Robin's PR", "category": "reviews"},
    {
        "start": "14:00",
        "end": "16:00",
        "what": "Export button",
        "category": "work",
        "card": "EX-15",
    },
]

# The user's week and calendar: short Mondays, a holiday, a morning off and a freeze.
WEEK = """[monday]
ends = "15:30"
"""
CALENDAR = """[founders-day]
kind = "holiday"
start_date = {0}

[dentist]
kind = "time-off"
start_date = {1}
end_time = "11:00"

[month-end]
kind = "freeze"
start_date = {2}
end_date = {3}
"""

# Who the user works with, on what, and where it's talked about
TABLES = {
    "people": """[robin]
name = "Robin"
text = "Runs the export project."
updates = "A direct message."

[sam]
name = "Sam"
text = "Decides what the app does next."
""",
    "projects": """[export]
name = "Export"
text = "Getting data out as files."
tell = ["robin"]
""",
    "channels": """[team]
name = "#team"
text = "The whole team."
posts = ["standup", "review", "time-off"]

[export-team]
name = "#export-team"
posts = ["blocked", "testing", "known-issue"]
projects = ["export"]
""",
    "meetings": """[team-sync]
name = "Team sync"
text = "What everyone is on."

[export-sync]
name = "Export weekly sync"
people = ["robin", "sam"]
project = "export"
prep = "What moved since the last one, and anything new to show."
prep_minutes = 10
""",
}
SETTINGS = """tell = ["sam"]
board = "The team's board, at board.example.com."
board_query = "Cards assigned to the user that aren't done."
card_link = "https://board.example.com/{card}"
"""
# The board as read on the last morning. Its "Waiting" is a status the workflow doesn't have.
BOARD = [
    {"card": "EX-12", "title": "Retry logic", "status": "In Progress", "due": 4},
    {"card": "EX-15", "title": "Export button", "status": "Waiting", "due": 4},
]

# time, session, folder, kind and the rest
LOG = [
    ("08:50", MORNING, APP, "typed", {}),
    ("10:02", MORNING, APP, "typed", {"branch": "EX-12-retry"}),
    ("10:40", MORNING, APP, "typed", {"branch": "EX-12-retry"}),
    ("11:30", MORNING, APP, "found", {"text": "The retry never waits: its delay is 0."}),
    ("11:52", MORNING, APP, "typed", {"branch": "EX-12-retry"}),
    ("13:05", REVIEWS, SITE, "typed", {"branch": "main"}),
    ("13:40", REVIEWS, SITE, "done", {"text": "Reviewed Robin's PR."}),
    ("14:10", MORNING, APP, "typed", {"branch": "EX-15-export"}),
    ("15:45", MORNING, APP, "typed", {"branch": "EX-15-export"}),
]

# card, what happened, on which of the workdays, and the rest, with due dates as workdays too
CARDS = [
    ("EX-12", "add", 0, {"title": "Retry logic", "kind": "feature"}),
    ("EX-12", "start", 0, {}),
    ("EX-12", "estimate", 0, {"hours": 8, "draft": [5, 7, 10]}),
    ("EX-12", "due", 0, {"date": 3}),
    ("EX-15", "add", 0, {"title": "Export button", "kind": "feature", "project": "export"}),
    ("EX-15", "start", 0, {}),
    ("EX-15", "due", 0, {"date": 4}),
    ("EX-12", "due", 1, {"date": 4, "why": "The retry delay needs its own fix.", "agreed": True}),
    ("EX-20", "add", 2, {"title": "Login bug", "kind": "bug-fix"}),
    ("EX-20", "start", 2, {}),
    ("EX-15", "block", 2, {"why": "Waiting for the new icon."}),
    ("EX-20", "close", 3, {}),
]


# follow-up (None adds one), what happened, on which of the workdays, and the rest
ICON = {"who": "Robin", "text": "The new icon", "type": "team", "card": "EX-15"}
FORMAT = {"who": "Sam", "text": "Which export format to use", "type": "stakeholder"}
FOLLOW_UPS = [
    (None, "wait", 2, {**ICON, "then": "Resume the card."}),
    (None, "action", 0, {"text": "Send the monthly numbers", "date": 3, "repeat": "month"}),
    (None, "wait", 1, FORMAT),
    (3, "nudged", 2, {}),
    (3, "close", 3, {"outcome": "CSV is enough."}),
    (2, "done", 3, {}),
    (None, "action", 3, {"text": "Book the release review", "date": 4}),
]

# kind, record (None adds one), what happened, on which of the workdays, and the rest
RETRY = "Set a delay in a test, and check that it waits."
SIGN_IN = "Sign-in works again for people with long passwords."
LATE = "The retry fix was a day late, which held up Robin's release. Retries now get a test first."
RECORDS = [
    ("decision", None, "add", 1, {"text": "Exports are CSV only.", "by": "Sam"}),
    ("decision", None, "add", 1, {"text": "Bugs come first.", "by": "user", "until": 3}),
    ("decision", 1, "change", 3, {"text": "Exports are CSV and Excel.", "by": "Sam"}),
    ("lesson", None, "add", 1, {"text": RETRY, "happened": "A retry never waited."}),
    ("lesson", 1, "edit", 2, {"changed": "A test for the delay.", "share": ["retro"]}),
    ("lesson", None, "add", 2, {"text": "Small changes are easier to undo.", "general": True}),
    ("track-record", None, "add", 3, {"type": "delivered", "text": SIGN_IN}),
    ("track-record", None, "add", 3, {"type": "misses", "text": LATE}),
    ("one-on-one", None, "add", 2, {"who": "Robin", "lines": ["Liked the export button."]}),
]


def workdays(today: date, count: int) -> list[date]:
    found = []
    while len(found) < count:
        if today.weekday() < 5:
            found.append(today)
        today -= timedelta(days=1)
    return found[::-1]


def make(root: Path, today: date) -> None:
    data.create(root)
    (root / "tables").mkdir()
    (root / "tables" / "weekdays.toml").write_text(WEEK)
    ahead = [today + timedelta(days=count) for count in (7, 8, 14, 16)]
    (root / "tables" / "calendar.toml").write_text(CALENDAR.format(*ahead))
    for table, text in TABLES.items():
        (root / "tables" / f"{table}.toml").write_text(text)
    (root / "settings.toml").write_text(SETTINGS)
    days = workdays(today, DAYS)
    for number, day in enumerate(days):

        def at(time: str, day: date = day) -> datetime:
            return clock.at(day, time, DAY_STARTS)

        plans.save(root, day, PLAN, DAY_STARTS, at("08:55"))
        for time, session, folder, kind, about in LOG:
            entries.add(root, session, kind, str(Path(folder).expanduser()), at(time), **about)
        if number == 2:  # a bug came in at noon, and the review went
            bug = {"start": "13:00", "end": "14:30", "what": "Login bug", "category": "work"}
            changes = [{"block": 4, "dropped": True}, {**bug, "card": "EX-20"}]
            plans.save(
                root, day, [*changes, {"block": 5, "start": "14:30"}], DAY_STARTS, at("12:35")
            )
        if number == 3:  # and one night ran past midnight
            late = str(Path(APP).expanduser())
            entries.add(root, "sample-late", "typed", late, at("00:20"), branch="EX-20-login")
    for card, what, on, about in CARDS:
        about = {
            name: days[value] if name in ("date", "due") else value for name, value in about.items()
        }
        cards.record(root, card, what, days[on], clock.at(days[on], "16:30", DAY_STARTS), **about)
    with mock.patch.dict(os.environ, WORKLOG_HOME=str(root.resolve())):
        settings = config.load({})  # the sample's own, not the user's
    for number, what, on, about in FOLLOW_UPS:
        about = {name: days[value] if name == "date" else value for name, value in about.items()}
        now = clock.at(days[on], "16:40", DAY_STARTS)
        follow_ups.record(root, settings, number, what, days[on], now, **about)
    for kind, number, what, on, about in RECORDS:
        about = {name: days[value] if name == "until" else value for name, value in about.items()}
        now = clock.at(days[on], "16:50", DAY_STARTS)
        records.record(root, settings, kind, number, what, days[on], now, **about)
    rows = [{**row, "due": days[row["due"]].isoformat()} for row in BOARD]
    board.save(root, rows, clock.at(days[-1], "08:50", DAY_STARTS))
    board.change(root, "EX-12", {"status": "Review"}, clock.at(days[-1], "11:55", DAY_STARTS))
    notes, _ = reference.start_notes(root, "export", "Export")
    text = notes.read_text().replace("## What it is\n", "## What it is\n\nFiles from a list.\n")
    notes.write_text(text)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    day = date.fromisoformat(sys.argv[2]) if len(sys.argv) == 3 else clock.now().date()
    make(Path(sys.argv[1]), day)
