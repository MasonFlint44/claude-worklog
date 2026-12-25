"""Waits and action items: `worklog wait`, `worklog action` and `worklog follow-ups`.

2026-03-10 is a Tuesday, and today is Friday the 20th."""

import json
from datetime import date, datetime

import pytest

from worklog import cards, cli, clock, config, data, follow_ups


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    today_is(monkeypatch, "2026-03-20")
    return tmp_path / "log"


def today_is(monkeypatch, day):
    moment = datetime.fromisoformat(f"{day}T10:00:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: moment)


def table(root, name, text):
    (root / "tables").mkdir(exist_ok=True)
    (root / "tables" / f"{name}.toml").write_text(text)


def run(capsys, *args):
    """The command's lines, which it has to have worked for."""
    assert cli.main(list(args)) == 0, capsys.readouterr().err
    out, err = capsys.readouterr()
    assert err == ""
    return out.splitlines()


def refused(capsys, root, *args):
    """Why it was refused, with nothing saved."""
    path = root / "follow-ups" / follow_ups.FILE
    before = path.read_bytes() if path.exists() else None
    assert cli.main(list(args)) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert before == (path.read_bytes() if path.exists() else None)
    return err


def wait(capsys, *more, on="2026-03-10", type="team"):
    return run(capsys, "wait", "add", "Robin", "The icon", "--type", type, "--on", on, *more)


def the(root, number=1):
    [item] = [item for item in follow_ups.read_all(root, []) if item.id == number]
    return item


def due(root, number=1):
    return follow_ups.due(config.load(), the(root, number))


# ---- waits ----


def test_a_wait_from_the_ask_to_the_answer(root, capsys):
    said = run(
        capsys,
        *("wait", "add", "Robin", "The  icon", "--type", "team", "--card", "EX-1"),
        *("--pr", "example/app#12", "--where", "#design", "--then", "Resume it."),
    )
    assert said == [
        "1. Robin: The icon (EX-1, example/app#12)",
        "- Waiting since Fri 2026-03-20; nudge on Wed 2026-03-25.",
        "- Type: Another team",
        "- Asked in: #design",
        "- Next: Resume it.",
    ]
    said = run(capsys, "wait", "close", "1", "Sent  it")
    assert said == [
        "1. Robin: The icon (EX-1, example/app#12)",
        "- Closed Fri 2026-03-20: Sent it",
        "- Type: Another team",
        "Next: Resume it.",
    ]
    assert run(capsys, "follow-ups") == ["Nothing is due."]


@pytest.mark.parametrize(
    ("type", "first", "later"),
    [("review", 11, 13), ("team", 13, 17), ("stakeholder", 11, 13), ("manager", 17, 19)],
)
def test_when_to_nudge_goes_by_the_type(root, capsys, type, first, later):
    wait(capsys, type=type)
    assert due(root) == date(2026, 3, first)
    run(capsys, "wait", "nudged", "1", "--on", "2026-03-12")
    assert due(root) == date(2026, 3, later)


def test_days_off_do_not_count(root, capsys):
    table(root, "calendar", '[off]\nkind = "holiday"\nstart_date = 2026-03-11\n')
    wait(capsys, type="review")
    assert due(root) == date(2026, 3, 12)


def test_a_wait_is_of_the_type_other_unless_said(root, capsys):
    said = run(capsys, "wait", "add", "Robin", "The icon")
    assert "- Type: Other" in said
    assert the(root).type == "other"


def test_a_later_nudge_can_have_its_own_number_or_the_first(root, capsys):
    table(
        root,
        "wait-types",
        '[a]\nname = "A"\ntext = "x"\nfirst_nudge = 1\nlater_nudges = 2\n'
        '[b]\nname = "B"\ntext = "x"\nfirst_nudge = 2\n',
    )
    for number, type in enumerate(("a", "b"), 1):
        wait(capsys, type=type)
        run(capsys, "wait", "nudged", str(number), "--on", "2026-03-11")
        assert due(root, number) == date(2026, 3, 13)


def test_the_last_nudge_counts_whichever_was_recorded_last(root, capsys):
    wait(capsys)
    said = run(capsys, "wait", "nudged", "1", "--on", "2026-03-17")
    assert "nudged Tue 2026-03-17; nudge on" in said[1]
    said = run(capsys, "wait", "nudged", "1", "--on", "2026-03-12")
    assert "nudged Tue 2026-03-17 (2 times); nudge on Fri 2026-03-20 (today)." in said[1]


def test_an_earlier_date_needs_no_reason_and_a_later_one_does(root, capsys):
    wait(capsys, on="2026-03-20")  # by the 25th
    run(capsys, "wait", "by", "1", "2026-03-24")
    problem = refused(capsys, root, "wait", "by", "1", "2026-03-25")
    assert "2026-03-25 is later than 2026-03-24, when it would be due; that needs a reason" in (
        problem
    )
    run(capsys, "wait", "by", "1", "2026-03-24")
    assert "needs a reason" in refused(capsys, root, "wait", "by", "1", "none")
    run(capsys, "wait", "by", "1", "none", "--why", "no hurry")
    assert due(root) == date(2026, 3, 25)
    run(capsys, "wait", "by", "1", "2026-03-31", "--why", "Robin is away")
    assert due(root) == date(2026, 3, 31)
    run(capsys, "wait", "nudged", "1")  # starts the count again
    assert due(root) == date(2026, 3, 25)


@pytest.mark.parametrize("command", ["add", "asked", "nudged"])
def test_a_later_date_needs_a_reason_from_the_start(root, capsys, command):
    if command == "add":
        args = ("wait", "add", "Robin", "The icon", "--type", "team")
    else:
        args = ("wait", command, "1")
        asking = ["--ask-by", "2026-03-20"] if command == "asked" else []
        run(capsys, "wait", "add", "Robin", "The icon", "--type", "team", *asking)
    assert "later than 2026-03-25" in refused(capsys, root, *args, "--by", "2026-03-26")
    run(capsys, *args, "--by", "2026-03-25")
    if command == "add":
        run(capsys, *args, "--by", "2026-03-26", "--why", "x")
        assert due(root, 2) == date(2026, 3, 26)


def test_changing_the_type_cannot_put_it_off_without_a_reason(root, capsys):
    wait(capsys, on="2026-03-20", type="review")
    assert "needs a reason" in refused(capsys, root, "wait", "edit", "1", "--type", "manager")
    run(capsys, "wait", "edit", "1", "--type", "manager", "--why", "it was wrong")
    assert due(root) == date(2026, 3, 27)
    run(capsys, "wait", "edit", "1", "--type", "review")


def test_a_question_not_asked_yet(root, capsys):
    said = run(capsys, "wait", "add", "Sam", "The format", "--ask-by", "2026-03-20")
    assert said[1] == "- Not asked yet; ask on Fri 2026-03-20 (today)."
    assert "hasn't been asked yet" in refused(capsys, root, "wait", "nudged", "1")
    assert "needs a date to ask by" in refused(
        capsys, root, "wait", "by", "1", "none", "--why", "x"
    )
    assert "needs a reason" in refused(capsys, root, "wait", "by", "1", "2026-03-23")
    said = run(capsys, "wait", "by", "1", "2026-03-23", "--why", "Sam is out")
    assert said[1] == "- Not asked yet; ask on Mon 2026-03-23."
    said = run(capsys, "wait", "asked", "1", "--where", "#app")
    assert said[1] == "- Waiting since Fri 2026-03-20; nudge on Wed 2026-03-25."
    assert "- Asked in: #app" in said
    assert "another ask is a nudge" in refused(capsys, root, "wait", "asked", "1")


def test_the_place_given_first_stays_when_its_asked(root, capsys):
    said = run(capsys, "wait", "add", "S", "x", "--ask-by", "2026-03-20", "--where", "#app")
    assert "- Ask in: #app" in said
    assert "- Asked in: #app" in run(capsys, "wait", "asked", "1")


def test_a_question_that_is_not_needed_can_be_closed(root, capsys):
    run(capsys, "wait", "add", "S", "x", "--ask-by", "2026-03-20")
    assert "- Closed Fri 2026-03-20: not needed" in run(capsys, "wait", "close", "1", "not needed")


def test_a_type_without_numbers_needs_a_date(root, capsys):
    table(root, "wait-types", '[approval]\nname = "Approval"\ntext = "x"\n')
    problem = refused(capsys, root, "wait", "add", "Sam", "OK to go", "--type", "approval")
    assert "the type approval doesn't say when to nudge, so give the date with --by" in problem
    run(capsys, "wait", "add", "Sam", "OK", "--type", "approval", "--by", "2026-03-24")
    assert due(root) == date(2026, 3, 24)
    assert "with --by" in refused(capsys, root, "wait", "nudged", "1")
    run(capsys, "wait", "nudged", "1", "--by", "2026-03-31")
    run(capsys, "wait", "add", "Sam", "x")
    problem = refused(capsys, root, "wait", "edit", "2", "--type", "approval")
    assert "with `wait by`" in problem


def test_a_type_that_is_gone_is_due_and_said(root, capsys):
    wait(capsys, on="2026-03-20", type="review")
    table(root, "wait-types", "[review]\non = false\n")
    said = run(capsys, "follow-ups")
    assert "when to nudge isn't known, since the type review doesn't say." in said[1]
    assert "To nudge" not in str(said)
    problem = refused(capsys, root, "wait", "add", "Sam", "x", "--type", "review")
    assert "there's no type of wait called review, only team, stakeholder" in problem
    run(capsys, "wait", "nudged", "1", "--by", "2026-03-23")
    run(capsys, "follow-ups", "undo", "1", "2", "--why", "it wasn't sent")
    run(capsys, "wait", "edit", "1", "--type", "team")


def test_with_no_working_days_the_date_is_not_known(root, capsys):
    wait(capsys)
    off = "".join(f"[{day}]\non = false\n" for day in config.WEEKDAYS)
    table(root, "weekdays", off)
    assert due(root) is None


def test_what_a_wait_is_for_can_be_changed_and_cleared(root, capsys):
    wait(capsys, "--card", "EX-1", "--pr", "example/app#1", "--then", "x", "--where", "y")
    said = run(
        capsys, "wait", "edit", "1", "--who", "Sam", "--what", "The logo", "--pr", "example/app#2"
    )
    assert said[0] == "1. Sam: The logo (EX-1, example/app#2)"
    clear = [arg for name in ("card", "pr", "then", "where") for arg in (f"--{name}", "none")]
    said = run(capsys, "wait", "edit", "1", *clear)
    assert said[0] == "1. Sam: The logo"
    assert len(said) == 3


def test_text_can_end_like_an_option(root, capsys):
    assert "- Next: a card" in run(capsys, "wait", "add", "R", "x", "--then", "a card")


def test_none_is_a_word_anywhere_else(root, capsys):
    assert run(capsys, "wait", "add", "None", "none")[0] == "1. None: none"
    assert run(capsys, "wait", "edit", "1", "--what", "none")[0] == "1. None: none"


@pytest.mark.parametrize(
    ("given", "saved"),
    [
        ("example/app.api#12", "example/app.api#12"),
        ("https://github.com/example/app/pull/12", "example/app#12"),
        ("https://github.com/example/app/pull/12/files#r1", "example/app#12"),
    ],
)
def test_a_pull_request(root, capsys, given, saved):
    wait(capsys, "--pr", given)
    assert the(root).pr == saved


@pytest.mark.parametrize("given", ["app#12", "#12", "example/app", "example/app#0", "a/b#1, 2"])
def test_what_is_not_a_pull_request(root, capsys, given):
    problem = refused(capsys, root, "wait", "add", "R", "x", "--pr", given)
    assert "isn't a pull request, such as owner/repo#12" in problem


def test_a_card_is_named_as_it_was_first_written(root, capsys):
    cards.record(root, "EX-1", "add", date(2026, 3, 10), title="Export")
    wait(capsys, "--card", "ex-1")
    assert the(root).card == "EX-1"
    assert "isn't a card's id" in refused(capsys, root, "wait", "add", "R", "x", "--card", "a/b")


# ---- action items ----


def test_an_action_item(root, capsys):
    said = run(capsys, "action", "add", "Book the room", "2026-03-23", "--card", "EX-1")
    assert said == ["1. Book the room (EX-1)", "- To do on Mon 2026-03-23."]
    assert "`move` needs a reason" in refused(capsys, root, "action", "move", "1", "2026-03-24")
    said = run(capsys, "action", "move", "1", "2026-03-24", "--why", "Sam is out")
    assert said[1:] == [
        "- To do on Tue 2026-03-24.",
        "- Moved Fri 2026-03-20 from Mon 2026-03-23 to Tue 2026-03-24: Sam is out",
    ]
    assert "already for" in refused(capsys, root, "action", "move", "1", "2026-03-24", "--why", "x")
    said = run(capsys, "action", "done", "1", "--on", "2026-03-20")
    assert said[1] == "- Done Fri 2026-03-20."


def test_dropping_needs_a_reason(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-23")
    assert "needs a reason" in refused(capsys, root, "action", "drop", "1")
    assert "doesn't repeat" in refused(capsys, root, "action", "skip", "1", "--why", "x")
    assert "- Dropped Fri 2026-03-20: not worth it" in run(
        capsys, "action", "drop", "1", "--why", "not worth it"
    )


@pytest.mark.parametrize(
    ("repeat", "first", "done", "following"),
    [
        ("week", "2026-03-16", "2026-03-16", "2026-03-23"),
        ("week", "2026-03-23", "2026-03-20", "2026-03-30"),  # early
        ("week", "2026-03-02", "2026-03-20", "2026-03-23"),  # missed ones aren't made up
        ("week", "2026-03-06", "2026-03-20", "2026-03-27"),
        ("2 weeks", "2026-03-20", "2026-03-20", "2026-04-03"),
        ("month", "2026-03-20", "2026-03-20", "2026-04-20"),
        ("month", "2026-01-31", "2026-02-01", "2026-02-28"),
        ("month", "2026-01-31", "2026-02-28", "2026-03-31"),  # the end doesn't stick at 28
        ("month", "2026-01-10", "2026-03-20", "2026-04-10"),
        ("month", "2026-01-25", "2026-03-20", "2026-03-25"),
        ("month", "2025-12-25", "2026-03-20", "2026-03-25"),
        ("3 months", "2026-02-10", "2026-03-20", "2026-05-10"),
        ("3 months", "2025-10-10", "2026-03-20", "2026-04-10"),
        ("year", "2025-03-21", "2026-03-20", "2026-03-21"),
        ("year", "2026-03-20", "2026-03-20", "2027-03-20"),
        ("first working day", "2026-03-02", "2026-03-20", "2026-04-01"),
        ("first working day", "2026-02-02", "2026-02-20", "2026-03-02"),
        ("first working day", "2026-02-02", "2026-03-02", "2026-04-01"),
        ("last working day", "2026-03-10", "2026-03-10", "2026-03-31"),
        ("last working day", "2026-02-27", "2026-03-20", "2026-03-31"),
        ("last working day", "2026-01-30", "2026-01-30", "2026-02-27"),
        ("5 years", "2026-03-27", "2026-03-20", "2031-03-27"),
        ("5 years", "2026-03-20", "2026-03-20", "2031-03-20"),
    ],
)
def test_when_one_that_repeats_comes_next(root, capsys, repeat, first, done, following):
    run(capsys, "action", "add", "x", first, "--repeat", repeat, "--on", min(first, done))
    said = run(capsys, "action", "done", "1", "--on", done)
    assert the(root).when == date.fromisoformat(following)
    assert "Last done" in said[1]


def test_holidays_move_the_first_working_day_but_not_one_already_set(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "first working day")
    off = '[off]\nkind = "holiday"\nstart_date = 2026-04-01\n'
    table(root, "calendar", off)
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 4, 2)
    table(root, "calendar", off + "end_date = 2026-04-03\n")
    assert the(root).when == date(2026, 4, 2)


def test_a_month_with_no_working_days_is_passed_over(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "first working day")
    leave = '[leave]\nkind = "time-off"\nstart_date = 2026-04-01\nend_date = {}\n'
    table(root, "calendar", leave.format("2026-05-04"))
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 5, 5)
    table(root, "calendar", leave.format("2036-05-04"))
    problem = refused(capsys, root, "action", "done", "1", "--why", "x")
    assert "no month in the next 5 years" in problem


def test_moving_it_once_does_not_change_the_pattern(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-17", "--repeat", "week", "--on", "2026-03-10")
    run(capsys, "action", "move", "1", "2026-03-20", "--why", "busy")
    said = run(capsys, "action", "done", "1")
    assert said == [
        "1. x",
        "- To do on Tue 2026-03-24. Last done Fri 2026-03-20.",
        "- Repeats: every week",
    ]


def test_editing_the_pattern_starts_it_from_the_date_now(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-17", "--repeat", "week", "--on", "2026-03-10")
    run(capsys, "action", "move", "1", "2026-03-20", "--why", "Fridays are better")
    run(capsys, "action", "edit", "1", "--repeat", "2 weeks")
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 4, 3)


@pytest.mark.parametrize("which", ["done", "skip"])
def test_an_undo_cannot_leave_later_dates_in_the_wrong_round(root, capsys, which):
    """It would hide the round that comes back."""
    run(capsys, "action", "add", "x", "2026-03-13", "--repeat", "week", "--on", "2026-03-10")
    run(capsys, "action", which, "1", "--on", "2026-03-13", "--why", "x")
    run(capsys, "action", "move", "1", "2026-03-24", "--why", "x")
    undo = ("follow-ups", "undo", "1", "2", "--why", "x")
    assert "event 3 (move, 2026-03-20) came after that" in refused(capsys, root, *undo)
    run(capsys, "follow-ups", "undo", "1", "3", "--why", "x")
    run(capsys, "action", "done", "1")
    assert "event 5 (done, 2026-03-20) came after that" in refused(capsys, root, *undo)
    run(capsys, "follow-ups", "undo", "1", "5", "--why", "x")
    run(capsys, "action", "edit", "1", "--what", "y")  # has no date
    run(capsys, *undo)
    assert the(root).when == date(2026, 3, 13)


def test_undoing_what_made_it_repeat_waits_for_what_came_after(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20")
    run(capsys, "action", "edit", "1", "--repeat", "week")
    run(capsys, "action", "done", "1")
    undo = ("follow-ups", "undo", "1", "2", "--why", "x")
    assert "undo that first" in refused(capsys, root, *undo)
    run(capsys, "follow-ups", "undo", "1", "3", "--why", "x")
    run(capsys, *undo)
    assert the(root).repeat == ""


def test_undoing_a_move_waits_for_a_pattern_set_from_it(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "week")
    run(capsys, "action", "move", "1", "2026-03-27", "--why", "x")
    run(capsys, "action", "edit", "1", "--repeat", "month")
    undo = ("follow-ups", "undo", "1", "2", "--why", "x")
    assert "event 3 (edit" in refused(capsys, root, *undo)


def test_a_first_pattern_cannot_go_behind_a_move(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-19", "--on", "2026-03-13")
    run(capsys, "action", "move", "1", "2026-04-09", "--why", "x")
    repeat = ("action", "edit", "1", "--repeat", "month")
    assert "event 2 (move" in refused(capsys, root, *repeat, "--on", "2026-03-18")
    run(capsys, *repeat)
    run(capsys, "follow-ups", "undo", "1", "3", "--why", "x")


def test_one_done_before_it_was_added_can_be_recorded(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "week")
    run(capsys, "action", "done", "1", "--on", "2026-03-19")
    assert the(root).when == date(2026, 3, 27)


def test_the_order_matters_after_the_pattern_is_gone(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-16", "--repeat", "month", "--on", "2026-03-10")
    run(capsys, "action", "done", "1", "--on", "2026-03-18")
    run(capsys, "action", "edit", "1", "--repeat", "none")
    for args in (
        ("edit", "1", "--repeat", "week"),
        ("move", "1", "2026-03-23", "--why", "x"),
    ):
        problem = refused(capsys, root, "action", *args, "--on", "2026-03-11")
        assert "event 2 (done, 2026-03-18) came after that" in problem
    run(capsys, "action", "done", "1", "--on", "2026-03-20")


def test_a_reason_to_ask_late_is_not_one_to_nudge_late(root, capsys):
    run(capsys, "wait", "add", "S", "x", "--ask-by", "2026-03-12", "--on", "2026-03-10")
    run(capsys, "wait", "by", "1", "2026-04-30", "--why", "after the launch", "--on", "2026-03-13")
    problem = refused(capsys, root, "wait", "asked", "1", "--on", "2026-03-12")
    assert "2026-04-30 is later than 2026-03-17" in problem


def test_an_earlier_move_can_be_undone_without_a_pattern(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20")
    for day in ("2026-03-23", "2026-03-24"):
        run(capsys, "action", "move", "1", day, "--why", "x")
    run(capsys, "follow-ups", "undo", "1", "2", "--why", "x")
    assert the(root).when == date(2026, 3, 24)


def test_done_twice_in_a_day_has_to_be_meant(root, capsys):
    """Two sessions may both record it."""
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "week")
    run(capsys, "action", "done", "1")
    problem = refused(capsys, root, "action", "done", "1")
    assert "already done or skipped on 2026-03-20, and is next for 2026-03-27" in problem
    run(capsys, "action", "done", "1", "--why", "next week's too")
    assert the(root).when == date(2026, 4, 3)


def test_the_next_date_goes_by_the_pattern_when_done_before_a_later_one(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "week")
    run(capsys, "action", "move", "1", "2026-03-30", "--why", "x")
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 3, 27)


def test_a_new_pattern_starts_after_the_moved_date(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "week")
    run(capsys, "action", "move", "1", "2026-03-30", "--why", "x")
    run(capsys, "action", "edit", "1", "--repeat", "2 weeks")
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 4, 13)


def test_a_next_date_on_a_day_off_is_said(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-18", "--repeat", "month", "--on", "2026-03-18")
    said = run(capsys, "action", "done", "1")
    assert said[-1] == "Sat 2026-04-18 isn't a working day."


def test_a_month_has_one_first_working_day_even_if_a_holiday_moves_it(root, capsys, monkeypatch):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "first working day")
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 4, 1)
    table(root, "calendar", '[off]\nkind = "holiday"\nstart_date = 2026-04-01\n')
    today_is(monkeypatch, "2026-03-31")
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 5, 1)


def test_skipping_one_and_stopping(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20", "--repeat", "week")
    assert "needs a reason" in refused(capsys, root, "action", "skip", "1")
    said = run(capsys, "action", "skip", "1", "--why", "nothing to send")
    assert said[1] == "- To do on Fri 2026-03-27."
    assert (the(root).done, the(root).skipped) == ([], [date(2026, 3, 20)])
    run(capsys, "action", "edit", "1", "--repeat", "none")
    assert "- Done Fri 2026-03-20." in run(capsys, "action", "done", "1")


def test_a_repeat_can_start_on_one_that_did_not(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-20")
    run(capsys, "action", "edit", "1", "--repeat", "month")
    run(capsys, "action", "done", "1")
    assert the(root).when == date(2026, 4, 20)


def test_what_happened_to_one_that_repeats_is_recorded_in_order(root, capsys):
    """An earlier move would land in the round after it."""
    run(capsys, "action", "add", "x", "2026-03-10", "--repeat", "week", "--on", "2026-03-10")
    run(capsys, "action", "done", "1", "--on", "2026-03-12")
    late = ("action", "move", "1", "2026-03-30", "--why", "x", "--on")
    problem = refused(capsys, root, *late, "2026-03-11")
    assert (
        "event 2 (done, 2026-03-12) came after that, and its date follows from it; undo that first"
        in problem
    )
    run(capsys, "action", "edit", "1", "--what", "y", "--on", "2026-03-11")  # it has no date
    run(capsys, *late, "2026-03-12")
    run(capsys, "follow-ups", "undo", "1", "4", "--why", "x")
    run(capsys, "follow-ups", "undo", "1", "2", "--why", "x")
    assert the(root).when == date(2026, 3, 10)
    run(capsys, *late, "2026-03-11")


@pytest.mark.parametrize(
    ("given", "saved", "said"),
    [
        ("Every 2 weeks", "2 week", "every 2 weeks"),
        ("weekly", "week", "every week"),
        ("1 week", "week", "every week"),
        ("every 1 week", "week", "every week"),
        ("first working day of each month", "first working day", "every month, on the first"),
        ("Monthly", "month", "every month"),
        ("yearly", "year", "every year"),
        ("last working day", "last working day", "every month, on the last working day"),
    ],
)
def test_how_often_can_be_said_in_other_words(root, capsys, given, saved, said):
    lines = run(capsys, "action", "add", "x", "2026-03-23", "--repeat", given)
    assert lines[2].startswith(f"- Repeats: {said}")
    assert the(root).repeat == saved


@pytest.mark.parametrize("given", ["daily", "0 weeks", "weeks 2", "working day", ""])
def test_a_repeat_that_is_not_one(root, capsys, given):
    problem = refused(capsys, root, "action", "add", "x", "2026-03-23", "--repeat", given)
    assert "isn't how often it repeats" in problem or "can't be empty" in problem


@pytest.mark.parametrize("given", ["6 years", "61 months"])
def test_a_repeat_too_far_apart(root, capsys, given):
    problem = refused(capsys, root, "action", "add", "x", "2026-03-23", "--repeat", given)
    assert "more than 5 years between" in problem


def test_the_longest_repeats_are_allowed(root, capsys):
    for repeat in ("60 months", "99 weeks"):
        run(capsys, "action", "add", "x", "2026-03-20", "--repeat", repeat)


# ---- what's due ----


def test_what_is_due_and_what_to_do(root, capsys):
    run(capsys, "action", "add", "Send the numbers", "2026-03-20")
    wait(capsys, type="review")
    run(capsys, "wait", "add", "Sam", "The format", "--ask-by", "2026-03-19", "--on", "2026-03-18")
    run(capsys, "action", "add", "Later", "2026-03-23")
    said = run(capsys, "follow-ups")
    assert [line for line in said if line[0:1].isdecimal()] == [
        "2. Robin: The icon",
        "3. Sam: The format",
        "1. Send the numbers",
        "1 more is open, for later (`--open` lists them).",
    ]
    assert "- Waiting since Tue 2026-03-10; nudge on Wed 2026-03-11, which has passed." in said
    assert sum("- To nudge: Ask again where the review was asked" in line for line in said) == 1
    help = said[said.index("What to do:") + 1 : -1]
    assert [line.split(":")[0].split(",")[0] for line in help] == [
        "- Before a nudge or a question is drafted",
        "- No answer",
        "- Not asked yet",
        "- To do",
    ]


@pytest.mark.parametrize(
    ("args", "there", "missing"),
    [
        (("action", "add", "x", "2026-03-20"), ["- To do: `"], ["look for the answer"]),
        (
            ("wait", "add", "S", "x", "--ask-by", "2026-03-20"),
            ["look for the answer", "- Not asked yet: draft"],
            ["No answer", "- To do"],
        ),
        (
            ("wait", "add", "S", "x", "--on", "2026-03-10"),
            ["look for the answer", "- No answer: draft"],
            ["Not asked yet", "- To do", "- To nudge"],
        ),
    ],
)
def test_only_the_help_that_is_needed(root, capsys, args, there, missing):
    run(capsys, *args)
    said = "\n".join(run(capsys, "follow-ups"))
    assert all(text in said for text in there)
    assert not any(text in said for text in missing)
    assert "more" not in said.splitlines()[-1]


def test_nothing_due(root, capsys):
    assert run(capsys, "follow-ups") == ["Nothing is due."]
    assert run(capsys, "follow-ups", "--open") == ["There are no open follow-ups."]
    assert run(capsys, "follow-ups", "--all") == ["There are no follow-ups."]
    for _ in range(2):
        run(capsys, "action", "add", "x", "2026-03-23")
    assert run(capsys, "follow-ups") == [
        "Nothing is due.",
        "2 more are open, for later (`--open` lists them).",
    ]


def test_the_lists(root, capsys):
    run(capsys, "action", "add", "a|b", "2026-03-24")
    wait(capsys, on="2026-03-20")
    run(capsys, "action", "add", "c", "2026-03-23")
    for number, day in (("4", "2026-03-18"), ("5", "2026-03-19"), ("6", "2026-03-19")):
        run(capsys, "action", "add", "d", "2026-03-23", "--on", "2026-03-17")
        run(capsys, "action", "done", number, "--on", day)
    rows = run(capsys, "follow-ups", "--open")
    assert rows == [
        "| # | What | State |",
        "| --- | --- | --- |",
        "| 3 | c | To do on Mon 2026-03-23. |",
        "| 1 | a\\|b | To do on Tue 2026-03-24. |",
        "| 2 | Robin: The icon | Waiting since Fri 2026-03-20; nudge on Wed 2026-03-25. |",
    ]
    everything = run(capsys, "follow-ups", "--all")
    assert everything[:5] == rows
    assert [row.split()[1] for row in everything[5:]] == ["6", "5", "4"]


def test_one_of_them_and_its_history(root, capsys):
    wait(capsys, "--by", "2026-03-12")
    run(capsys, "wait", "by", "1", "none", "--why", "no hurry", "--on", "2026-03-11")
    run(capsys, "wait", "nudged", "1", "--on", "2026-03-20")
    run(capsys, "follow-ups", "undo", "1", "3", "--why", "it wasn't sent")
    assert run(capsys, "follow-ups", "show", "1")[-5:] == [
        "What happened:",
        "1. Tue 2026-03-10 wait, who Robin, text The icon, type team, by Thu 2026-03-12"
        " (recorded Fri 2026-03-20)",
        "2. Wed 2026-03-11 by, cleared: no hurry (recorded Fri 2026-03-20)",
        "3. Fri 2026-03-20 nudged [undone]",
        "4. Fri 2026-03-20 undo, event 3: it wasn't sent",
    ]
    assert "there's no follow-up 2" in refused(capsys, root, "follow-ups", "show", "2")


# ---- what's refused, and mistakes ----


@pytest.mark.parametrize(
    ("args", "problem"),
    [
        (("wait", "close", "9", "x"), "there's no follow-up 9"),
        (("wait", "close", "x", "x"), "'x' isn't a follow-up's number"),
        (("wait", "close", "1", " "), "needs what came of it"),
        (("wait", "nudged", "2"), "2 is an action item; use `worklog action`"),
        (("action", "done", "1"), "1 is a wait; use `worklog wait`"),
        (("wait", "nudged", "1", "--on", "2026-03-09"), "wasn't asked until 2026-03-10"),
        (("wait", "close", "1", "x", "--on", "2026-03-09"), "wasn't asked until 2026-03-10"),
        (("wait", "nudged", "1", "--on", "2026-03-21"), "2026-03-21 hasn't come yet"),
        (("wait", "nudged", "1", "--by", "2026-03-19"), "2026-03-19 is before 2026-03-20"),
        (("wait", "by", "1", "2026-03-19"), "2026-03-19 is before 2026-03-20"),
        (("wait", "by", "1", "soon"), "'soon' isn't a date"),
        (("wait", "edit", "1"), "needs something to change"),
        (("wait", "edit", "1", "--why", "x"), "needs something to change"),
        (("wait", "edit", "1", "--type", "x"), "there's no type of wait called x"),
        (("wait", "add", "", "x"), "needs its who"),
        (("wait", "add", "S", ""), "needs what it's for"),
        (("wait", "add", "S", "x\x1b"), "control characters"),
        (
            ("wait", "add", "S", "x", "--ask-by", "2026-03-23", "--by", "2026-03-24"),
            "can be set once it's been asked",
        ),
        (("wait", "add", "S", "x", "--ask-by", "2026-03-19"), "2026-03-19 is before"),
        (("action", "add", "x", "2026-03-19"), "2026-03-19 is before 2026-03-20"),
        (("action", "add", "x", "2036-03-19"), "more than 5 years from now"),
        (("action", "move", "2", "2026-03-19", "--why", "x"), "2026-03-19 is before"),
        (("follow-ups", "undo", "1", "1"), "needs a reason"),
        (("follow-ups", "undo", "1", "7", "--why", "x"), "there's no event 7"),
        (("wait", "close", "3", "x"), "3 was closed on 2026-03-20; undo that, or add a new one"),
        (("action", "done", "4"), "4 was done on"),
        (("action", "done", "5"), "5 was dropped on"),
    ],
)
def test_what_cannot_be_recorded(root, capsys, args, problem):
    wait(capsys)
    run(capsys, "action", "add", "x", "2026-03-23")
    run(capsys, "wait", "add", "S", "x")
    run(capsys, "wait", "close", "3", "y")
    for number, how in (("4", ["done"]), ("5", ["drop"])):
        run(capsys, "action", "add", "x", "2026-03-23")
        run(capsys, "action", *how, number, *(["--why", "x"] if how == ["drop"] else []))
    assert problem in refused(capsys, root, *args)


@pytest.mark.parametrize(
    "args",
    [
        ("wait",),
        ("wait", "x", "1"),
        ("wait", "close"),
        ("wait", "close", "1"),
        ("wait", "add", "S"),
        ("wait", "add", "S", "x", "y"),
        ("wait", "add", "S", "x", "--repeat", "week"),
        ("wait", "nudged", "1", "--card", "EX-1"),
        ("wait", "nudged", "1", "--open"),
        ("wait", "by", "1", "--by", "2026-03-23"),
        ("action", "add", "x"),
        ("action", "edit", "1", "--who", "S"),
        ("follow-ups", "--open", "--all"),
        ("follow-ups", "--why", "x"),
        ("follow-ups", "show", "1", "--open"),
        ("follow-ups", "show"),
        ("follow-ups", "x"),
        ("follow-ups", "undo", "1", "--why", "x"),
    ],
)
def test_a_wrong_command_shows_how(root, capsys, args):
    assert cli.main(list(args)) == 2
    assert "worklog wait add WHO WHAT" in capsys.readouterr().err


def test_a_nudge_recorded_late_keeps_a_date_already_given(root, capsys):
    wait(capsys)
    run(capsys, "wait", "by", "1", "2026-03-30", "--why", "away", "--on", "2026-03-12")
    run(capsys, "wait", "nudged", "1", "--on", "2026-03-11")
    assert due(root) == date(2026, 3, 30)


def test_with_cards_that_cannot_be_read_nothing_is_saved(root, capsys):
    (root / "cards").write_text("not a folder")
    problem = refused(capsys, root, "wait", "add", "S", "x", "--card", "EX-1")
    assert "couldn't read" in problem


def test_what_was_added_by_mistake_is_taken_back_last_and_its_number_not_used(root, capsys):
    wait(capsys)
    run(capsys, "wait", "nudged", "1")
    problem = refused(capsys, root, "follow-ups", "undo", "1", "1", "--why", "x")
    assert "that added it, so undo everything else first" in problem
    run(capsys, "follow-ups", "undo", "1", "2", "--why", "x")
    said = run(capsys, "follow-ups", "undo", "1", "1", "--why", "x")
    assert said == ["1 isn't a follow-up any more."]
    assert "what added it is missing" in refused(capsys, root, "wait", "nudged", "1")
    assert run(capsys, "action", "add", "x", "2026-03-23")[0] == "2. x"
    assert run(capsys, "follow-ups", "--all")[2:] == ["| 2 | x | To do on Mon 2026-03-23. |"]


def test_an_undo_that_leaves_something_that_does_not_fit_is_refused(root, capsys):
    run(capsys, "wait", "add", "S", "x", "--ask-by", "2026-03-20")
    run(capsys, "wait", "asked", "1")
    run(capsys, "wait", "nudged", "1")
    problem = refused(capsys, root, "follow-ups", "undo", "1", "2", "--why", "x")
    assert "that doesn't fit event 3 (nudged, 2026-03-20): 1 hasn't been asked yet" in problem


def test_a_day_off_is_said(root, capsys):
    said = run(capsys, "action", "add", "x", "2026-03-21")
    assert said[-1] == "Sat 2026-03-21 isn't a working day."
    said = run(capsys, "wait", "add", "S", "x", "--by", "2026-03-22")
    assert said[-1] == "Sun 2026-03-22 isn't a working day."


@pytest.mark.parametrize(
    "change",
    [
        {"id": "1"},
        {"id": None},
        {"number": True},
        {"what": "later"},
        {"on": "x"},
        {"by": "x"},
        {"by": 5},
        {"pr": "x"},
        {"text": ""},
    ],
)
def test_a_line_that_cannot_be_read_stops_changes_and_is_said(root, capsys, change):
    wait(capsys)
    run(capsys, "action", "add", "x", "2026-03-23")
    path = root / "follow-ups" / follow_ups.FILE
    first, second = path.read_text().splitlines()
    path.write_text(json.dumps({**json.loads(first), **change}) + f"\n{second}\n")
    assert "couldn't read the event at" in refused(capsys, root, "action", "done", "2")
    assert cli.main(["follow-ups", "--open"]) == 1
    out, err = capsys.readouterr()
    assert "| 2 | x |" in out
    assert "couldn't read the event at" in err
    assert cli.main(["follow-ups"]) == 1
    assert capsys.readouterr().out.startswith("Nothing is due in what could be read.")


def test_events_that_contradict_each_other_are_said_and_can_be_undone(root, capsys):
    run(capsys, "action", "add", "x", "2026-03-23")
    run(capsys, "action", "done", "1")
    path = root / "follow-ups" / follow_ups.FILE
    again = json.loads(path.read_text().splitlines()[1]) | {"number": 3}
    path.write_text(path.read_text() + json.dumps(again) + "\n")
    assert cli.main(["follow-ups", "--all"]) == 1
    assert f"{path}: 1: 1 was done on 2026-03-20" in capsys.readouterr().err
    assert "was done on" in refused(capsys, root, "follow-ups", "show", "1")
    assert "- Done" in run(capsys, "follow-ups", "undo", "1", "3", "--why", "twice")[1]


def test_a_field_from_a_later_version_is_left_out(root, capsys):
    wait(capsys)
    path = root / "follow-ups" / follow_ups.FILE
    path.write_text(json.dumps({**json.loads(path.read_text()), "mood": "good"}) + "\n")
    assert the(root).events[0].about.keys() == {"who", "text", "type"}


def test_they_are_read_only_in_their_own_format(root, capsys):
    (root / "format.json").write_text('{"follow-ups": 2}')
    for args in (("follow-ups",), ("action", "add", "x", "2026-03-23")):
        assert "a newer worklog has updated the follow-ups" in refused(capsys, root, *args)


def test_without_a_data_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "none"))
    assert cli.main(["follow-ups"]) == 1
    assert "no data folder" in capsys.readouterr().err


def test_every_event_has_a_command_and_a_way_to_apply():
    from worklog import follow_up_commands

    events = {
        what for group in follow_up_commands.COMMANDS.values() for what, _, _ in group.values()
    }
    assert events == set(follow_ups.REQUIRED)
    assert set(follow_ups.APPLY) == events - {"undo"}


@pytest.mark.parametrize("value", ["0", "251", "true", '"1"'])
def test_a_types_numbers_have_to_be_sensible(root, value):
    table(root, "wait-types", f"[review]\nfirst_nudge = {value}\n[team]\nfirst_nudge = 250\n")
    loaded = config.load()
    assert len(loaded.problems) == 1
    assert "review: first_nudge has to be" in loaded.problems[0]
    types = loaded.tables["wait-types"]
    assert (types["review"]["first_nudge"], types["team"]["first_nudge"]) == (1, 250)
