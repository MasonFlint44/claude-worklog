"""Day plans: the plan now, what it said at any moment, what changed, and what can't."""

import json
import resource
import signal
import time
from datetime import date, datetime

import pytest

from worklog import cli, clock, data, plans

DAY = date(2026, 3, 10)


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    return tmp_path / "log"


def at(time, day="2026-03-10"):
    return datetime.fromisoformat(f"{day}T{time}:00").astimezone()


def block(start, end, what="Work", **more):
    return {"start": start, "end": end, "what": what, **more}


def save(root, now, *changes):
    return plans.save(root, DAY, list(changes), "06:00", at(now))


def read(root):
    problems = []
    plan = plans.read(root, DAY, problems)
    assert problems == []
    return plan


# ---- saving ----


def test_blocks_are_numbered_and_come_back_by_time(root):
    made = save(root, "08:00", block("13:00", "14:00", "B"), block("09:00", "10:00", "A"))
    assert [(number, b.what) for number, b in made.items()] == [(2, "A"), (1, "B")]
    assert read(root).now() == made


def test_a_number_is_never_used_again(root):
    save(root, "08:00", block("09:00", "10:00"), block("10:00", "11:00"))
    save(root, "08:05", {"block": 2, "dropped": True})
    assert list(save(root, "08:06", block("11:00", "12:00"))) == [1, 3]


def test_a_change_keeps_the_other_fields_and_can_clear_one(root):
    save(root, "08:00", block("13:00", "14:00", "A", card="EX-1", category="work", focus=True))
    changed = save(root, "09:00", {"block": 1, "end": "15:00", "card": None})[1]
    assert (changed.start, changed.end) == (at("13:00"), at("15:00"))
    assert (changed.card, changed.category, changed.focus) == (None, "work", True)
    assert save(root, "09:01", {"block": 1, "focus": False})[1].focus is False


def test_saving_what_is_already_there_adds_nothing(root):
    save(root, "08:00", block("13:00", "14:00"))
    before = (root / "plans" / "2026-03-10.jsonl").read_bytes()
    save(root, "09:00", {"block": 1, "end": "14:00"})
    assert (root / "plans" / "2026-03-10.jsonl").read_bytes() == before


def test_times_after_midnight_belong_to_the_same_workday(root):
    made = save(root, "20:00", block("23:00", "01:00", "Deploy"), block("01:00", "06:00", "Watch"))
    assert made[1].end == at("01:00", "2026-03-11")
    assert made[2].start == at("01:00", "2026-03-11")
    assert made[2].end == at("06:00", "2026-03-11")


@pytest.fixture
def chicago(monkeypatch):
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize(
    ("day", "ends"),
    [
        (date(2026, 3, 7), "2026-03-08T06:00:00-05:00"),
        (date(2026, 10, 31), "2026-11-01T06:00:00-06:00"),
        (date(2026, 3, 10), "2026-03-11T06:00:00-05:00"),
    ],
)
def test_the_end_of_the_workday_is_right_when_the_clocks_change(root, chicago, day, ends):
    now = clock.at(day, "20:00", "06:00")
    made = plans.save(root, day, [block("22:00", "06:00", "Deploy")], "06:00", now)
    assert made[1].end.isoformat() == ends


def test_the_end_of_the_workday_follows_the_setting(root):
    changes = [block("22:00", "04:30", "Deploy")]
    made = plans.save(root, DAY, changes, "04:30", at("20:00"))
    assert made[1].end == at("04:30", "2026-03-11")


def test_a_save_that_does_not_fit_on_the_disk_changes_nothing(root):
    save(root, "08:00", block("09:00", "10:00", "A"), block("13:00", "14:00", "Review"))
    path = root / "plans" / "2026-03-10.jsonl"
    before = path.read_bytes()
    old_signal = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    old_limit = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (len(before) + 60, old_limit[1]))
    try:
        with pytest.raises(OSError, match="no room to write"):
            save(root, "12:00", {"block": 2, "dropped": True}, block("13:00", "14:00", "Bug"))
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, old_limit)
        signal.signal(signal.SIGXFSZ, old_signal)
    assert path.read_bytes() == before


def test_a_save_cut_off_by_a_crash_is_gone_whole(root):
    save(root, "08:00", block("09:00", "10:00", "A"), block("13:00", "14:00", "Review"))
    path = root / "plans" / "2026-03-10.jsonl"
    before = path.read_bytes()
    save(root, "12:00", {"block": 2, "dropped": True}, block("13:00", "14:00", "Bug"))
    path.write_bytes(path.read_bytes()[:-40])
    assert [b.what for b in read(root).now().values()] == ["A", "Review"]
    path.write_bytes(before + b'{"time": "2026-03-10T12:00:00-05:00", "changes": [{"block": 2}')
    save(root, "12:05", {"block": 2, "what": "Review 2"})
    assert [b.what for b in read(root).now().values()] == ["A", "Review 2"]


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ([{"block": 9, "end": "15:00"}], "there's no block 9"),
        ([{"block": 3.0, "end": "15:00"}], "block has to be a block's number"),
        ([{"block": True, "end": "15:00"}], "block has to be a block's number"),
        ([{"block": [3], "end": "15:00"}], "block has to be a block's number"),
        (["14:00"], "a change is a block's fields"),
        ([{"block": 1, "end": "12:00"}], r"block 1 \(Early\) is over"),
        ([{"block": 1, "dropped": True}], "is over"),
        ([{"block": 2, "start": "10:30"}], "has begun, so its start can't change"),
        ([{"block": 2, "end": "10:20"}], "to end a block now, drop it"),
        ([block("10:00", "10:30")], "would be over already"),
        ([block("14:00", "13:00")], "ends before it starts"),
        ([block("14:00", "14:00")], "ends before it starts"),
        ([block("2pm", "15:00")], "start has to be a time"),
        ([{"start": "14:00"}], "a block needs end and what"),
        ([block("14:00", "15:00", "")], "a block needs what"),
        ([block("14:00", "15:00", colour="red")], "no field called colour"),
        ([block("14:00", "15:00", card=12)], "card can't be 12"),
        ([block("14:00", "15:00", None)], "what can't be None"),
        ([{"block": 3, "dropped": True, "end": "15:00"}], "its number and nothing else"),
        ([{"block": 3, "dropped": True}, {"block": 3, "end": "15:00"}], "there's no block 3"),
    ],
)
def test_a_change_that_cannot_be_made_is_said_and_nothing_is_saved(root, changes, problem):
    early, now, later = (
        block("08:00", "09:00", "Early"),
        block("10:00", "12:00", "Now"),
        block("13:00", "14:00", "Later"),
    )
    save(root, "07:00", early, now, later)
    before = (root / "plans" / "2026-03-10.jsonl").read_bytes()
    with pytest.raises(plans.PlanError, match=problem):
        save(root, "10:45", block("16:00", "17:00", "Fine"), *changes)
    assert (root / "plans" / "2026-03-10.jsonl").read_bytes() == before


def test_a_block_is_over_the_moment_it_ends_and_begun_the_moment_it_starts(root):
    save(root, "08:00", block("09:00", "10:00", "A"), block("10:00", "11:00", "B"))
    with pytest.raises(plans.PlanError, match="is over"):
        save(root, "10:00", {"block": 1, "end": "10:30"})
    with pytest.raises(plans.PlanError, match="has begun"):
        save(root, "10:00", {"block": 2, "start": "10:30"})
    with pytest.raises(plans.PlanError, match="over already"):
        save(root, "10:00", block("09:30", "10:00"))


def test_a_plan_with_a_damaged_line_is_not_added_to(root):
    save(root, "08:00", block("09:00", "10:00"))
    path = root / "plans" / "2026-03-10.jsonl"
    path.write_text("damaged\n" + path.read_text())
    with pytest.raises(plans.PlanError, match="couldn't read line 1"):
        save(root, "08:10", block("11:00", "12:00"))


def test_a_first_line_that_only_drops_a_block_is_no_plan(root):
    line = '{"time": "2026-03-10T08:00:00-05:00", "changes": [{"block": 1, "dropped": true}]}\n'
    (root / "plans").mkdir()
    (root / "plans" / "2026-03-10.jsonl").write_text(line)
    assert read(root).changes() == []


WHOLE = {"block": 1, "start": "2026-03-10T09:00:00-05:00", "end": "2026-03-10T10:00:00-05:00"}
SAVED = "2026-03-10T08:00:00-05:00"


@pytest.mark.parametrize(
    "line",
    [
        {"changes": [{"block": 1, "dropped": True}]},
        {"time": SAVED, "changes": 5},
        {"time": SAVED, "changes": ["x"]},
        {"time": SAVED, "changes": [{"block": "1", "dropped": True}]},
        {"time": SAVED, "changes": [{"block": 1, "what": "No times"}]},
        {"time": SAVED, "changes": [WHOLE]},
        {"time": SAVED, "changes": [{**WHOLE, "what": 5}]},
        {"time": SAVED, "changes": [{**WHOLE, "what": "A", "card": 12}]},
        {"time": SAVED, "changes": [{**WHOLE, "what": "A", "start": "2026-03-10T09:00:00"}]},
        {"time": SAVED, "changes": [{**WHOLE, "what": "A"}, {"block": 2}]},
    ],
)
def test_a_line_that_is_no_save_is_said(root, line, capsys):
    (root / "plans").mkdir()
    (root / "plans" / "2026-03-10.jsonl").write_text(json.dumps(line) + "\n")
    problems = []
    assert plans.read(root, DAY, problems).history == []
    assert "couldn't read the save at" in problems[0]
    assert cli.main(["plan", "2026-03-10"]) == 1


# ---- what it said at the time ----


def test_time_is_compared_with_the_plan_as_it_stood_then(root):
    save(root, "08:00", block("09:00", "12:00", "Feature"), block("13:00", "15:00", "Review"))
    save(root, "13:30", {"block": 2, "dropped": True}, block("13:30", "15:00", "Bug"))
    plan = read(root)
    said = {time: [b.what for b in plan.planned(at(time))] for time in ("13:10", "13:30", "14:00")}
    assert said == {"13:10": ["Review"], "13:30": ["Bug"], "14:00": ["Bug"]}
    assert plan.planned(at("12:00")) == []  # a block ends where the next begins
    assert plan.planned(at("07:00")) == []


def test_adding_a_block_late_does_not_plan_the_time_before(root):
    save(root, "08:00", block("09:00", "10:00"))
    save(root, "13:20", block("13:00", "15:00", "Bug"))
    plan = read(root)
    assert plan.planned(at("13:10")) == []
    assert [b.what for b in plan.planned(at("13:20"))] == ["Bug"]


# ---- what changed ----


def test_changes_count_once_the_day_is_going(root):
    """Until its first block begins, the plan is still being made."""
    save(root, "08:00", block("09:00", "10:00", "A"), block("11:00", "12:00", "B"))
    save(root, "08:30", {"block": 2, "what": "B2"}, block("13:00", "14:00", "C"))
    assert read(root).changes() == []
    save(root, "09:30", {"block": 2, "dropped": True}, {"block": 3, "start": "13:30"})
    save(root, "09:40", block("15:00", "16:00", "D"))
    dropped, moved, added = read(root).changes()
    assert (dropped.old.what, dropped.new) == ("B2", None)
    assert (moved.old.start, moved.new.start) == (at("13:00"), at("13:30"))
    assert (added.old, added.new.what) == (None, "D")


def test_the_day_is_going_once_any_block_begins_whenever_it_was_added(root):
    save(root, "08:00", block("13:00", "15:00", "Review"))
    save(root, "08:05", block("09:00", "12:00", "Feature"))
    save(root, "10:30", {"block": 2, "dropped": True}, block("10:30", "12:00", "Bug"))
    dropped, added = read(root).changes()
    assert (dropped.old.what, added.new.what) == ("Feature", "Bug")


def test_a_block_dropped_before_it_began_does_not_start_the_day(root):
    save(root, "08:00", block("11:00", "12:00", "B"), block("09:00", "10:00", "A"))
    save(root, "08:30", {"block": 2, "dropped": True})
    save(root, "09:30", {"block": 1, "what": "B2"})
    assert read(root).changes() == []
    save(root, "11:30", {"block": 1, "end": "11:45"})
    assert len(read(root).changes()) == 1


def test_a_change_the_moment_the_first_block_begins(root):
    save(root, "08:00", block("09:00", "10:00", "A"))
    save(root, "09:00", {"block": 1, "dropped": True}, block("10:00", "11:00", "B"))
    save(root, "09:30", {"block": 2, "what": "B2"})
    assert [c.new.what for c in read(root).changes()] == ["B2"]


def test_the_first_block_to_begin_starts_the_day_in_any_order(root):
    save(root, "08:00", block("11:00", "12:00", "B"), block("09:00", "10:00", "A"))
    save(root, "09:30", {"block": 1, "dropped": True})
    assert len(read(root).changes()) == 1


def test_a_plan_made_late_counts_changes_from_when_it_was_saved(root):
    save(root, "10:16", block("10:00", "12:00", "A"))
    save(root, "10:20", {"block": 1, "end": "11:00"})
    assert len(read(root).changes()) == 1


# ---- the command ----


def test_the_command_shows_the_plan_and_what_changed(root, capsys):
    save(root, "08:00", block("09:00", "10:00", "A | B", focus=True), block("11:00", "12:00", "C"))
    assert cli.main(["plan", "2026-03-10"]) == 0
    out = capsys.readouterr().out
    assert "| 1 | 09:00–10:00 | A \\| B |  |  | yes |" in out
    assert "Changed" not in out
    save(root, "09:30", {"block": 2, "dropped": True}, {"block": 1, "end": "10:30"})
    save(root, "09:40", {"block": 1, "card": "EX-1"}, block("13:00", "14:00", "D"))
    cli.main(["plan", "2026-03-10"])
    out = capsys.readouterr().out
    assert "| changed 09:30, was 09:00–10:00; changed 09:40 |" in out
    assert "| dropped 09:30 |" in out
    assert "| added 09:40 |" in out


def test_the_command_shows_one_time_zone(root, chicago, capsys):
    """Planned in New York, then changed after flying to Chicago."""
    monday = [block("16:00", "17:00", "Call"), block("10:00", "12:00", "Work")]
    new_york = datetime.fromisoformat
    rows = [
        {
            "block": number,
            "start": new_york(f"2026-03-10T{b['start']}-04:00").isoformat(),
            "end": new_york(f"2026-03-10T{b['end']}-04:00").isoformat(),
            "what": b["what"],
        }
        for number, b in enumerate(monday, 1)
    ]
    (root / "plans").mkdir()
    line = json.dumps({"time": "2026-03-10T08:00:00-04:00", "changes": rows})
    (root / "plans" / "2026-03-10.jsonl").write_text(line + "\n")
    save(root, "13:00", {"block": 1, "start": "16:00", "end": "17:00"})
    cli.main(["plan", "2026-03-10"])
    out = capsys.readouterr().out
    assert "| 2 | 09:00–11:00 | Work" in out
    assert "| 1 | 16:00–17:00 | Call |  |  |  | changed 13:00, was 15:00–16:00 |" in out


def test_dropped_blocks_are_listed_in_order(root, capsys):
    save(root, "08:00", block("09:00", "12:00", "A"), block("13:00", "14:00", "B"))
    save(root, "08:00", block("14:00", "15:00", "C"))
    save(root, "10:00", {"block": 2, "dropped": True})
    cli.main(["plan", "2026-03-10"])
    rows = capsys.readouterr().out.splitlines()[2:]
    assert [row.split(" | ")[2] for row in rows] == ["A", "B", "C"]


def test_today_is_the_workday_by_the_setting(root, capsys, monkeypatch):
    monkeypatch.setattr(clock, "now", lambda: at("05:00"))
    cli.main(["plan"])
    assert "for 2026-03-09" in capsys.readouterr().out
    (root / "settings.toml").write_text('day_starts = "04:30"\n')
    cli.main(["plan"])
    assert "for 2026-03-10" in capsys.readouterr().out


def test_the_command_without_a_plan(root, capsys):
    assert cli.main(["plan"]) == 0
    assert "There's no plan for" in capsys.readouterr().out


def test_the_command_says_what_is_wrong(root, capsys, monkeypatch):
    assert cli.main(["plan", "tuesday"]) == 1
    (root / "plans").mkdir()
    (root / "plans" / "2026-03-10.jsonl").write_text("damaged\n")
    assert cli.main(["plan", "2026-03-10"]) == 1
    shown = capsys.readouterr()
    assert "couldn't read line 1" in shown.err
    assert "no plan" not in shown.out
    monkeypatch.setenv("WORKLOG_HOME", "/nowhere")
    assert cli.main(["plan"]) == 1
    assert "no data folder" in capsys.readouterr().err
