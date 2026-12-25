"""Cards: what happened to each, where that leaves it, and `worklog card`.

2026-03-10 is a Tuesday, and today is Friday the 20th."""

import json
from datetime import date, datetime, timedelta

import pytest

from worklog import card_commands, cards, cli, clock, config, data, events


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    moment = datetime.fromisoformat("2026-03-20T10:00:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: moment)
    return tmp_path / "log"


def march(day):
    return date(2026, 3, day)


def happened(root, *events):
    """Record events, each as what, the day in March, and its fields."""
    card = None
    for what, day, *about in events:
        card = cards.record(root, "EX-1", what, march(day), **(about[0] if about else {}))
    return card


ADDED = ("add", 9, {"title": "Export"})
STARTED = ("start", 10)
DUE = ("due", 10, {"date": march(18)})


def run(capsys, *args):
    """The command's lines, which it has to have worked for."""
    assert cli.main(["card", *args]) == 0, capsys.readouterr().err
    out, err = capsys.readouterr()
    assert err == ""
    return out.splitlines()


def refused(capsys, *args):
    assert cli.main(["card", *args]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    return err


# ---- where a card stands ----


def test_a_card_from_start_to_finish(root):
    assert happened(root, ADDED).state == "not started"
    assert happened(root, STARTED).state == "in progress"
    assert happened(root, ("block", 11, {"why": "access"})).state == "blocked"
    assert happened(root, ("pause", 12, {"by": "Sam", "why": "an outage"})).state == "paused"
    assert happened(root, ("resume", 16)).state == "in progress"
    card = happened(root, ("close", 17))
    assert card.state == "closed"
    assert (card.started, card.closed) == (march(10), march(17))
    assert [(stop.start, stop.until, stop.paused) for stop in card.stops] == [
        (march(11), march(12), False),
        (march(12), march(16), True),
    ]
    assert cards.read(root, "EX-1", []) == card


def test_a_card_can_be_blocked_before_it_starts_and_closed_while_blocked(root):
    card = happened(root, ADDED, ("block", 10, {"why": "x"}), ("resume", 11), ("start", 11))
    assert card.state == "in progress"
    card = happened(root, ("block", 12, {"why": "y"}), ("close", 13))
    assert card.stops[-1].until == march(13)


def test_what_happened_earlier_can_be_recorded_later(root):
    """Work often begins before the card is added, or a close is remembered the next day."""
    card = happened(root, ("add", 12, {"title": "Export"}), ("close", 18), ("start", 10))
    assert (card.started, card.closed) == (march(10), march(18))


@pytest.mark.parametrize(
    ("events", "problem"),
    [
        ([("start", 10)], "EX-1 isn't in worklog yet; add it first"),
        ([ADDED, ADDED], "already in worklog"),
        ([ADDED, STARTED, ("start", 11)], "was started on 2026-03-10"),
        ([ADDED, ("block", 9, {"why": "x"}), STARTED], "is blocked; resume it first"),
        ([ADDED, ("block", 9, {"why": "x"}), ("block", 10, {"why": "x"})], "already blocked"),
        ([ADDED, ("pause", 10, {"by": "Sam", "why": "x"})], "hasn't started"),
        (
            [
                ADDED,
                STARTED,
                ("pause", 10, {"by": "Sam", "why": "x"}),
                ("pause", 11, {"by": "Sam", "why": "x"}),
            ],
            "already paused",
        ),
        ([ADDED, STARTED, ("resume", 10)], "isn't blocked or paused"),
        ([ADDED, ("close", 10), ("close", 11)], "was closed on 2026-03-10; reopen it first"),
        ([ADDED, ("close", 10), DUE], "reopen it first"),
        ([ADDED, ("close", 10), ("start", 11)], "reopen it first"),
        ([ADDED, ("close", 10), ("block", 11, {"why": "x"})], "reopen it first"),
        (
            [ADDED, STARTED, ("close", 10), ("pause", 11, {"by": "Sam", "why": "x"})],
            "reopen it first",
        ),
        ([ADDED, ("close", 10), ("resume", 11)], "reopen it first"),
        ([ADDED, ("close", 10), ("estimate", 11, {"hours": 2})], "reopen it first"),
        ([ADDED, ("close", 10), ("left", 11, {"hours": 2})], "reopen it first"),
        ([ADDED, ("close", 10), ("plan", 11, {"start": march(12)})], "reopen it first"),
        ([ADDED, ("reopen", 10, {"why": "x"})], "isn't closed"),
        ([ADDED, ("close", 10, {"dropped": True})], "dropping a card needs a reason"),
        ([ADDED, ("block", 10)], "`block` needs a reason"),
        ([ADDED, ("block", 10, {"why": " "})], "why can't be empty"),
        ([ADDED, ("block", 10, {"why": "a\nb"})], "why has to be one line"),
        ([ADDED, ("edit", 10, {"title": "a\x1b[31mb"})], "title has control characters"),
        ([ADDED, ("edit", 10, {"title": "bad\udcff"})], "title has characters that aren't text"),
        ([ADDED, ("plan", 10, {"steps": [(march(18), "\udcff")]})], "a step has characters"),
        ([ADDED, ("estimate", 10, {"hours": 10**400})], "has to be hours"),
        (
            [
                ADDED,
                DUE,
                ("due", 11, {"why": "x"}),
                ("due", 12, {"date": march(20), "told": march(11)}),
            ],
            "counts from when the date was cleared",
        ),
        (
            [ADDED, DUE, ("due", 12, {"date": march(20), "why": "x", "told": march(9)})],
            "2026-03-09 is before that due date was set, on 2026-03-10",
        ),
        ([ADDED, ("close", 10), ("start", 10)], "if this came before that, undo it"),
        ([ADDED, ("edit", 10)], "needs a title, a kind or a project"),
        ([ADDED, ("plan", 10, {"why": "x"})], "`plan` needs a start"),
        ([ADDED, ("start", 10, {"title": "x"})], "`start` has no title"),
        ([ADDED, ("start", 21)], "2026-03-21 hasn't come yet"),
        ([ADDED, ("due", 10, {"date": date(2126, 3, 18)})], "more than 5 years"),
        ([ADDED, ("plan", 10, {"steps": [(date(2126, 3, 18), "x")]})], "more than 5 years"),
        ([ADDED, ("plan", 10, {"steps": [(march(18), " ")]})], "a step can't be empty"),
        ([ADDED, ("due", 10, {"date": march(9)})], "is before 2026-03-10"),
        ([ADDED, ("due", 10)], "no due date to clear"),
        ([ADDED, DUE, DUE], "already due 2026-03-18"),
        ([ADDED, DUE, ("due", 11, {"date": march(19)})], "needs a reason"),
        ([ADDED, ("due", 10, {"date": march(18), "agreed": True})], "only a due date that moves"),
        (
            [ADDED, STARTED, ("pause", 10, {"by": "Sam", "why": "x", "agreed": True})],
            "`pause` has no agreed",
        ),
        ([ADDED, STARTED, ("pause", 10, {"why": "x"})], "`pause` needs who decided it"),
        (
            [ADDED, STARTED, ("pause", 10, {"by": "user", "why": "x", "told": march(10)})],
            "only a due date that moves takes `told`",
        ),
        ([ADDED, DUE, ("due", 11, {"why": "x", "agreed": True})], "once the new date is known"),
        (
            [ADDED, DUE, ("due", 11, {"date": march(19), "why": "x", "told": march(21)})],
            "2026-03-21 hasn't come yet",
        ),
        ([ADDED, ("estimate", 10, {"hours": 0})], "can't be 0 hours"),
        ([ADDED, ("estimate", 10, {"hours": float("nan")})], "has to be hours"),
        ([ADDED, ("estimate", 10, {"hours": -1})], "has to be hours"),
        ([ADDED, ("estimate", 10, {"hours": True})], "has to be hours"),
        ([ADDED, ("estimate", 10, {"hours": 2, "draft": [1, 2]})], "three numbers"),
        ([ADDED, ("estimate", 10, {"hours": 2, "draft": [3, 2, 1]})], "from low to high"),
        ([ADDED, ("estimate", 10, {"hours": 2}), ("estimate", 11, {"hours": 3})], "a reason"),
        (
            [
                ADDED,
                ("estimate", 10, {"hours": 2}),
                ("estimate", 11, {"hours": 3, "draft": [1, 2, 3], "why": "x"}),
            ],
            "only a card's first estimate has a draft",
        ),
        ([ADDED, ("undo", 10, {"event": 5, "why": "x"})], "there's no event 5"),
        (
            [ADDED, STARTED, *[("undo", 10, {"event": 2, "why": "x"})] * 2],
            "event 2 is already undone",
        ),
        (
            [
                ADDED,
                STARTED,
                ("undo", 10, {"event": 2, "why": "x"}),
                ("undo", 10, {"event": 3, "why": "x"}),
            ],
            "event 3 is an undo",
        ),
        ([ADDED, STARTED, ("undo", 10, {"event": 1, "why": "x"})], "undo everything else first"),
    ],
)
def test_what_does_not_fit_is_refused_and_not_saved(root, events, problem):
    path = root / "cards" / "EX-1.jsonl"
    happened(root, *events[:-1])
    before = path.read_bytes() if path.exists() else None
    with pytest.raises(cards.CardError) as error:
        happened(root, events[-1])
    assert problem in str(error.value)
    assert (path.read_bytes() if path.exists() else None) == before


def test_an_earlier_event_has_to_fit_the_later_ones(root):
    happened(root, ADDED, STARTED, ("block", 12, {"why": "x"}))
    with pytest.raises(cards.CardError, match=r"doesn't fit event 3 \(block, 2026-03-12\)"):
        happened(root, ("block", 11, {"why": "y"}))


def test_a_mistake_is_undone_and_stays_in_the_file(root):
    happened(root, ADDED, STARTED, DUE, ("due", 11, {"date": march(28), "why": "typo"}))
    card = happened(root, ("undo", 11, {"event": 4, "why": "the wrong date"}))
    assert (card.due, card.moves) == (march(18), [])
    assert [event.number for event in card.events] == [1, 2, 3, 4, 5]
    assert happened(root, ("note", 12, {"text": "x"})).events[-1].number == 6


def test_a_card_added_by_mistake_can_be_taken_back_and_added_again(root):
    assert happened(root, ADDED, ("undo", 9, {"event": 1, "why": "x"})) is None
    assert cards.read(root, "EX-1", []) is None
    assert cards.read_all(root, []) == []
    assert happened(root, ADDED).events[-1].number == 3


# ---- due dates ----


def test_the_first_date_is_agreed_and_a_later_one_is_a_move(root):
    card = happened(root, ADDED, STARTED, DUE)
    assert (card.due, card.moves) == (march(18), [])
    about = {"date": march(23), "why": "access", "told": march(12), "agreed": True}
    (move,) = happened(root, ("due", 13, about)).moves
    assert move == cards.Move(march(13), march(12), march(18), march(23), "access", True, 4)


def test_a_cleared_date_and_the_next_one_are_one_move(root):
    happened(root, ADDED, STARTED, DUE)
    card = happened(root, ("due", 12, {"why": "waiting to hear"}))
    assert (card.due, card.undated, card.moves[0].new) == (None, True, None)
    card = happened(root, ("due", 16, {"date": march(25)}))
    assert (card.due, card.undated, card.moves[0].agreed) == (march(25), False, None)
    assert [(move.on, move.old, move.new) for move in card.moves] == [
        (march(12), march(18), march(25))
    ]
    assert len(happened(root, ("due", 17, {"date": march(26), "why": "x"})).moves) == 2


def test_a_pause_clears_the_date_and_the_same_one_again_is_no_move(root):
    card = happened(root, ADDED, STARTED, DUE, ("pause", 11, {"by": "Sam", "why": "outage"}))
    assert (card.due, card.moves[0].agreed) == (None, None)
    card = happened(root, ("resume", 12), ("due", 12, {"date": march(18)}))
    assert (card.due, card.moves) == (march(18), [])


AGREED = "[agreed-dates]\non = true\n"


def turn_on_agreeing(root):
    (root / "tables").mkdir()
    (root / "tables" / "standards.toml").write_text(AGREED)


def test_after_someone_elses_pause_the_date_is_agreed_with_them(root, capsys):
    turn_on_agreeing(root)
    happened(root, ADDED, STARTED, DUE, ("pause", 11, {"by": "Sam", "why": "outage"}))
    said = run(capsys, "resume", "EX-1", "--on", "2026-03-16")
    assert "- Paused Wed 2026-03-11 to Mon 2026-03-16, by Sam: outage" in said
    again = ("due", "EX-1", "2026-03-25", "--on", "2026-03-16")
    problem = refused(capsys, *again)
    assert "was 2026-03-25 agreed with Sam, who paused it? Ask the user" in problem
    said = str(run(capsys, *again, "--agreed"))
    assert "to Wed 2026-03-25, 5 working days' notice, after a pause by Sam, agreed: outage" in said
    # The next one didn't come from the pause.
    problem = refused(capsys, "due", "EX-1", "2026-03-27", "--why", "x")
    assert "agreed with whoever is owed it" in problem


def test_a_new_date_after_someone_elses_pause_can_be_not_agreed(root, capsys):
    turn_on_agreeing(root)
    happened(root, ADDED, STARTED, DUE, ("pause", 11, {"by": "Sam", "why": "outage"}))
    said = str(run(capsys, "due", "EX-1", "2026-03-25", "--not-agreed"))
    assert "after a pause by Sam, not agreed: outage" in said


def test_without_the_standard_a_pause_agrees_nothing(root):
    pause = ("pause", 11, {"by": "Sam", "why": "x"})
    (move,) = happened(root, ADDED, STARTED, DUE, pause, ("due", 16, {"date": march(25)})).moves
    assert (move.agreed, move.paused_by) == (None, "Sam")


def test_after_the_users_own_pause_it_has_to_be_said(root, capsys):
    turn_on_agreeing(root)
    happened(root, ADDED, STARTED, DUE)
    run(
        capsys, "pause", "EX-1", "--by", "User", "--why", "another card first", "--on", "2026-03-11"
    )
    before = (root / "cards" / "EX-1.jsonl").read_bytes()
    problem = refused(capsys, "due", "EX-1", "2026-03-25")
    assert "was 2026-03-25 agreed with whoever is owed it? Ask the user" in problem
    assert (root / "cards" / "EX-1.jsonl").read_bytes() == before
    said = run(capsys, "due", "EX-1", "2026-03-25", "--agreed")
    assert "- Paused Wed 2026-03-11, and still is, by you: another card first" in said
    assert "after a pause by you, agreed: another card first" in str(said)


def test_a_move_has_to_say_whether_it_was_agreed_only_with_the_standard(root, capsys):
    happened(root, ADDED, DUE)
    said = str(run(capsys, "due", "EX-1", "2026-03-24", "--why", "x"))
    assert "agreed" not in said
    said = str(run(capsys, "due", "EX-1", "2026-03-25", "--why", "x", "--agreed"))
    assert "agreed" not in said  # it's kept, for when the standard is on
    assert "agreed" not in str(run(capsys, "show", "EX-1"))
    turn_on_agreeing(root)
    said = run(capsys, "note", "EX-1", "an earlier move without it stops nothing")
    assert [line.count("agreed") for line in said if "Moved" in line] == [0, 1]
    assert "agreed with whoever" in refused(capsys, "due", "EX-1", "2026-03-26", "--why", "x")
    said = str(run(capsys, "due", "EX-1", "2026-03-26", "--why", "x", "--not-agreed"))
    assert "notice, not agreed: x" in said
    assert "not agreed: x" in run(capsys, "show", "EX-1")[-1]


def test_a_cleared_date_is_asked_about_once_the_new_one_is_known(root, capsys):
    turn_on_agreeing(root)
    happened(root, ADDED, DUE)
    run(capsys, "due", "EX-1", "none", "--why", "waiting to hear")
    assert "agreed with whoever" in refused(capsys, "due", "EX-1", "2026-03-25")
    run(capsys, "due", "EX-1", "2026-03-25", "--agreed")


@pytest.mark.parametrize(
    ("before", "by", "whom"),
    [
        (("due", 11, {"why": "wait"}), "Sam", "Sam, who paused it"),
        (("due", 11, {"why": "wait"}), "user", "whoever is owed it"),
        (("pause", 11, {"by": "user", "why": "wait"}), "Sam", "Sam, who paused it"),
        (("pause", 11, {"by": "Sam", "why": "wait"}), "user", "whoever is owed it"),
    ],
)
def test_the_date_is_agreed_with_whoever_paused_it_last(root, capsys, before, by, whom):
    turn_on_agreeing(root)
    happened(root, ADDED, STARTED, DUE, before)
    if before[0] == "pause":
        happened(root, ("resume", 12))
    happened(root, ("pause", 12, {"by": by, "why": "outage"}))
    assert f"agreed with {whom}?" in refused(capsys, "due", "EX-1", "2026-03-25")
    said = str(run(capsys, "due", "EX-1", "2026-03-25", "--agreed"))
    assert f"after a pause by {'you' if by == 'user' else by}, agreed: wait; then outage" in said
    assert len(cards.read(root, "EX-1", []).moves) == 1


def test_an_earlier_date_recorded_late_leaves_the_next_one_unanswered(root, capsys):
    turn_on_agreeing(root)
    happened(root, ADDED, STARTED)
    run(capsys, "due", "EX-1", "2026-03-18", "--on", "2026-03-16", "--why", "x")
    said = run(capsys, "due", "EX-1", "2026-03-17", "--on", "2026-03-13")
    missing = (
        "Nobody has said whether Wed 2026-03-18 was agreed: ask the user, then undo event 3 and"
        " record it again with --on 2026-03-16."
    )
    assert said[-1] == missing
    assert missing not in run(capsys, "note", "EX-1", "x")  # it's been said


def test_undo_repairs_a_card_that_contradicts_itself(root, capsys):
    happened(root, ADDED, STARTED, DUE, ("due", 11, {"date": march(20), "why": "x"}))
    path = root / "cards" / "EX-1.jsonl"
    again = json.loads(path.read_text().splitlines()[1]) | {"number": 5}
    path.write_text(path.read_text() + json.dumps(again) + "\n")
    turn_on_agreeing(root)
    assert "was started" in refused(capsys, "note", "EX-1", "x")
    said = run(capsys, "undo", "EX-1", "5", "--why", "twice")
    assert "Nobody has said" not in str(said)
    assert cards.read(root, "EX-1", []).started == march(10)


def test_moves_from_before_the_standard_was_on_are_left_alone(root, capsys):
    happened(root, ADDED, STARTED, DUE, ("due", 11, {"date": march(20), "why": "x"}))
    turn_on_agreeing(root)
    for args in (
        ("note", "EX-1", "typo"),
        ("undo", "EX-1", "5", "--why", "typo"),
        ("pause", "EX-1", "--by", "Sam", "--why", "x"),
    ):
        assert "Nobody has said" not in str(run(capsys, *args))


def test_people_can_hear_of_a_pause_later(root):
    about = {"by": "Sam", "why": "x", "told": march(13)}
    assert happened(root, ADDED, STARTED, DUE, ("pause", 11, about)).moves[0].told == march(13)


@pytest.mark.parametrize("name", ["user", "User", "the user", "me", "I", "myself", "you"])
def test_the_users_own_pause_by_any_name(root, capsys, name):
    happened(root, ADDED, STARTED)
    assert "by you: x" in str(run(capsys, "pause", "EX-1", "--by", name, "--why", "x"))
    assert cards.read(root, "EX-1", []).stops[0].by == "user"


def test_the_same_date_again_and_a_first_one_are_not_asked_about(root, capsys):
    turn_on_agreeing(root)
    run(capsys, "add", "EX-1", "Export")
    run(capsys, "start", "EX-1")
    run(capsys, "due", "EX-1", "2026-03-25")
    run(capsys, "pause", "EX-1", "--by", "user", "--why", "x")
    run(capsys, "due", "EX-1", "2026-03-25")
    assert cards.read(root, "EX-1", []).moves == []


def test_the_result_is_from_the_first_time_it_was_finished(root):
    card = happened(root, ADDED, STARTED, DUE, ("close", 17), ("reopen", 18, {"why": "a case"}))
    assert (card.state, card.due, card.finished) == ("in progress", None, (march(17), march(18)))
    card = happened(root, ("due", 18, {"date": march(19)}), ("close", 20))
    assert (card.moves, card.finished) == ([], (march(17), march(18)))


def test_dropping_a_card_is_not_finishing_it(root):
    dropped = ("close", 11, {"dropped": True, "why": "not needed"})
    card = happened(root, ADDED, STARTED, DUE, dropped)
    assert (card.state, card.finished) == ("dropped", None)
    card = happened(root, ("reopen", 12, {"why": "needed"}), ("close", 13))
    assert (card.state, card.finished) == ("closed", (march(13), None))


def test_a_card_reopened_with_no_date_known_starts_over(root):
    card = happened(root, ADDED, DUE, ("due", 11, {"why": "x"}), ("close", 12))
    assert card.finished == (march(12), march(18))  # the last date anyone was told
    card = happened(root, ("reopen", 13, {"why": "x"}), ("due", 13, {"date": march(24)}))
    assert [move.new for move in card.moves] == [None]


# ---- estimates and the plan ----


def test_estimates_and_what_is_left(root):
    card = happened(root, ADDED, ("estimate", 9, {"hours": 6, "draft": [4, 6, 9], "left": 6}))
    assert (card.draft, card.left) == ([4, 6, 9], (march(9), 6))
    assert happened(root, ("left", 11, {"hours": 0})).left == (march(11), 0)
    card = happened(root, ("estimate", 12, {"hours": 9.5, "why": "tests"}))
    assert card.estimates == [(march(9), 6), (march(12), 9.5)]
    assert (card.draft, card.left) == ([4, 6, 9], None)


def test_a_plan_changes_a_field_at_a_time(root):
    steps = [(march(17), "PR ready"), (march(16), "tests")]
    first = {"start": march(11), "due": march(18), "steps": steps}
    card = happened(root, ADDED, ("plan", 9, first))
    assert card.plan["steps"] == sorted(steps)
    card = happened(root, ("plan", 10, {"deploy": march(18), "start": None}))
    assert card.plan == {"due": march(18), "steps": sorted(steps), "deploy": march(18)}
    assert "due" not in happened(root, DUE).plan  # a date that's agreed isn't proposed
    assert happened(root, ("plan", 11, {"steps": []})).plan == {"deploy": march(18)}
    assert happened(root, ("close", 12)).plan == {}


def test_the_new_date_can_be_agreed_when_its_known(root):
    happened(root, ADDED, DUE, ("plan", 10, {"due": march(25)}))
    card = happened(root, ("due", 11, {"why": "waiting to hear"}))
    assert card.plan == {"due": march(25)}  # still only proposed
    card = happened(
        root, ("due", 16, {"date": march(25), "why": "they need a week", "agreed": True})
    )
    (move,) = card.moves
    assert (move.agreed, move.why) == (True, "waiting to hear; then they need a week")
    assert card.plan == {}


def test_a_note_can_be_cleared(root, capsys):
    happened(root, ADDED, ("note", 10, {"text": "x"}))
    assert "- Note: y z" in run(capsys, "note", "EX-1", "y\nz")
    assert "Note" not in str(run(capsys, "note", "EX-1", "none"))


# ---- the files ----


def test_a_field_from_a_later_version_is_left_out(root):
    happened(root, ADDED)
    path = root / "cards" / "EX-1.jsonl"
    path.write_text(json.dumps({**json.loads(path.read_text()), "parent": "EX-9"}) + "\n")
    problems = []
    assert cards.read(root, "EX-1", problems).title == "Export"
    assert problems == []


def test_when_the_first_line_is_damaged_only_that_is_said(root):
    happened(root, ADDED, STARTED)
    path = root / "cards" / "EX-1.jsonl"
    path.write_text("{oops}\n" + path.read_text().splitlines()[1] + "\n")
    problems = []
    assert cards.read(root, "EX-1", problems) is None
    assert len(problems) == 1
    assert "couldn't read line 1" in problems[0]


def test_an_exact_id_wins(root):
    happened(root, ADDED)
    folder = root / "cards"
    text = (folder / "EX-1.jsonl").read_text().replace("Export", "Other")
    (folder / "ex-1.jsonl").write_text(text)
    if len(list(folder.iterdir())) == 2:  # not where letter case doesn't count
        assert cards.read(root, "EX-1", []).title == "Export"
        assert cards.read(root, "ex-1", []).title == "Other"


def test_a_cards_id_is_as_first_written(root):
    happened(root, ADDED)
    assert cards.record(root, "ex-1", "start", march(10)).id == "EX-1"
    assert [path.name for path in (root / "cards").iterdir()] == ["EX-1.jsonl"]
    assert cards.read(root, "Ex-1", []).started


@pytest.mark.parametrize("card_id", ["", "../x", "a/b", ".hidden", "EX 1", "-x", "x" * 101])
def test_an_id_has_to_be_able_to_name_a_file(root, card_id):
    with pytest.raises(cards.CardError, match="isn't a card's id"):
        cards.record(root, card_id, "add", march(9), title="x")
    assert not (root / "cards").exists()


@pytest.mark.parametrize(
    "change",
    [
        {"what": "vanish"},
        {"on": "someday"},
        {"on": None},
        {"number": "2"},
        {"date": "soon"},
        {"date": 5},
        {"date": None},
        {"told": None},
        {"why": 5},
        {"what": "plan", "date": None, "steps": 5},
        {"what": "plan", "steps": [["2026-03-10"]]},
    ],
)
def test_a_line_that_cannot_be_read_stops_changes_and_is_said(root, change, capsys):
    happened(root, ADDED, DUE)
    path = root / "cards" / "EX-1.jsonl"
    first, second = path.read_text().splitlines()
    path.write_text(f"{first}\n{json.dumps({**json.loads(second), **change})}\n")
    problems = []
    cards.read(root, "EX-1", problems)
    assert len(problems) == 1
    assert "couldn't read the event at 2026-03-20" in problems[0]
    with pytest.raises(cards.CardError, match="couldn't read the event"):
        happened(root, STARTED)
    assert cli.main(["card", "show", "EX-1"]) == 1  # shown as far as it can be, and said
    assert "couldn't read the event" in capsys.readouterr().err


def test_events_that_contradict_each_other_are_said(root, capsys):
    happened(root, ADDED, STARTED)
    path = root / "cards" / "EX-1.jsonl"
    lines = path.read_text().splitlines()
    path.write_text("\n".join([*lines, lines[1]]) + "\n")
    assert "two events numbered 2" in refused(capsys, "show", "EX-1")
    assert cli.main(["card", "list"]) == 1
    assert "two events numbered 2" in capsys.readouterr().err


def test_a_card_is_read_only_in_its_own_format(root, capsys):
    (root / "format.json").write_text('{"cards": 2}')
    assert "a newer worklog has updated the cards" in refused(capsys, "list")


# ---- the command ----


def test_the_command_tells_a_cards_story(root, capsys):
    run(capsys, "add", "EX-1", "Export", "--kind", "feature", "--on", "2026-03-09")
    run(capsys, "start", "EX-1", "--on", "2026-03-10")
    run(capsys, "estimate", "EX-1", "6", "--draft", "4/6/9.5", "--on", "2026-03-10")
    run(capsys, "due", "EX-1", "2026-03-18", "--on", "2026-03-10")
    run(capsys, "block", "EX-1", "--why", "Access", "--on", "2026-03-11")
    run(capsys, "resume", "EX-1", "--on", "2026-03-13")
    about = ("--why", "Access took days", "--told", "2026-03-13", "--agreed")
    run(capsys, "due", "EX-1", "2026-03-24", "--on", "2026-03-16", *about)
    run(capsys, "estimate", "EX-1", "8", "--left", "2.5", "--why", "tests", "--on", "2026-03-17")
    run(capsys, "plan", "EX-1", "--deploy", "2026-03-23", "--step", "2026-03-23 PR merged")
    said = run(capsys, "note", "EX-1", "Nearly there")
    assert said == [
        "EX-1: Export (Feature)",
        "- In progress, started Tue 2026-03-10: 9 working days (2 blocked or paused) so far.",
        "- Blocked Wed 2026-03-11 to Fri 2026-03-13: Access",
        "- Due Tue 2026-03-24.",
        "- Moved Mon 2026-03-16 from Wed 2026-03-18 to Tue 2026-03-24, 3 working days' notice:"
        " Access took days",
        "- Estimate 6 h, then 8 h (drafted as 4/6/9.5); 2.5 h left on Tue 2026-03-17.",
        "- Deploy day: Mon 2026-03-23",
        "- By Mon 2026-03-23: PR merged",
        "- Note: Nearly there",
    ]
    shown = run(capsys, "show", "EX-1")
    assert shown[: len(said) + 2] == [*said, "", "What happened:"]
    assert shown[len(said) + 2 :] == [
        "1. Mon 2026-03-09 add, title Export, kind feature (recorded Fri 2026-03-20)",
        "2. Tue 2026-03-10 start (recorded Fri 2026-03-20)",
        "3. Tue 2026-03-10 estimate, hours 6, draft 4/6/9.5 (recorded Fri 2026-03-20)",
        "4. Tue 2026-03-10 due, date Wed 2026-03-18 (recorded Fri 2026-03-20)",
        "5. Wed 2026-03-11 block: Access (recorded Fri 2026-03-20)",
        "6. Fri 2026-03-13 resume (recorded Fri 2026-03-20)",
        "7. Mon 2026-03-16 due, date Tue 2026-03-24, told Fri 2026-03-13:"
        " Access took days (recorded Fri 2026-03-20)",
        "8. Tue 2026-03-17 estimate, hours 8, left 2.5: tests (recorded Fri 2026-03-20)",
        "9. Fri 2026-03-20 plan, deploy Mon 2026-03-23, Mon 2026-03-23 PR merged",
        "10. Fri 2026-03-20 note, text Nearly there",
    ]
    assert run(capsys, "close", "EX-1")[1] == (
        "- Closed Fri 2026-03-20, after 9 working days (2 blocked or paused); 2 working days early."
    )
    undone = run(capsys, "undo", "EX-1", "11", "--why", "too soon")
    assert undone == said
    assert run(capsys, "show", "EX-1")[-2:] == [
        "11. Fri 2026-03-20 close [undone]",
        "12. Fri 2026-03-20 undo, event 11: too soon",
    ]


@pytest.mark.parametrize(
    ("due", "closed", "said"),
    [
        (17, 17, "on time"),
        (17, 16, "1 working day early"),
        (13, 17, "2 working days late"),
        (13, 14, "late, by days off only"),
        (15, 13, "on time"),
        (None, 17, "it had no due date"),
    ],
)
def test_how_it_ended(root, capsys, due, closed, said):
    happened(root, ADDED, STARTED, *([("due", 10, {"date": march(due)})] if due else []))
    happened(root, ("close", closed))
    assert run(capsys, "show", "EX-1")[1].endswith(f"; {said}.")


@pytest.mark.parametrize(
    ("told", "notice"),
    [
        (17, "1 working day's notice"),
        (18, "0 working days' notice"),
        (19, "said only after it had passed"),
    ],
)
def test_the_notice_a_move_gave(root, capsys, told, notice):
    happened(root, ADDED, DUE, ("due", told, {"date": march(25), "why": "x"}))
    assert f"to Wed 2026-03-25, {notice}: x" in run(capsys, "show", "EX-1")[3]


def test_reopened_paused_and_undated_cards_say_so(root, capsys):
    happened(root, ADDED, STARTED, DUE, ("close", 11), ("reopen", 17, {"why": "a case"}))
    assert run(capsys, "show", "EX-1")[1:4] == [
        "- In progress, started Tue 2026-03-10: 6 working days so far.",  # not the 3 it was closed
        "- First finished Wed 2026-03-11, 5 working days early.",
        "- Reopened Tue 2026-03-17.",
    ]
    happened(root, ("due", 17, {"date": march(24)}), ("pause", 19, {"by": "Sam", "why": "outage"}))
    said = run(capsys, "show", "EX-1")
    assert said[1].startswith("- Paused, started")
    assert "- Paused Thu 2026-03-19, and still is, by Sam: outage" in said
    assert "- Its due date was Tue 2026-03-24; the new one isn't known." in said
    assert run(capsys, "list")[2] == "| EX-1 | Export | paused | not known |  |"
    assert (
        "from Tue 2026-03-24 with no new date yet, 3 working days' notice,"
        " after a pause by Sam: outage" in str(said)
    )
    said = run(capsys, "close", "EX-1", "--dropped", "--why", "no need")
    assert said[1] == "- Dropped Fri 2026-03-20."
    assert "isn't known" not in str(said)


def test_a_dropped_card_that_comes_back_says_so(root, capsys):
    happened(
        root, ADDED, ("close", 10, {"dropped": True, "why": "x"}), ("reopen", 11, {"why": "y"})
    )
    assert run(capsys, "show", "EX-1")[1:3] == ["- Not started.", "- Reopened Wed 2026-03-11."]


def test_days_closed_before_it_started_were_never_counted(root, capsys):
    dropped = ("close", 9, {"dropped": True, "why": "x"})
    happened(root, ADDED, dropped, ("reopen", 17, {"why": "y"}), ("start", 18))
    assert run(capsys, "show", "EX-1")[1].endswith("Wed 2026-03-18: 3 working days so far.")


@pytest.mark.parametrize(
    ("closed", "back", "count"),
    [
        (10, 12, 8),  # closed the day it started
        (11, 13, 8),  # back on a Friday
        (11, 14, 7),  # and on a Saturday
    ],
)
def test_the_days_it_was_closed_are_not_counted(root, capsys, closed, back, count):
    happened(root, ADDED, STARTED, ("close", closed), ("reopen", back, {"why": "x"}))
    assert f"{count} working days so far" in run(capsys, "show", "EX-1")[1]


def test_a_start_that_is_tomorrow_here_still_shows(root, capsys, monkeypatch):
    happened(root, ADDED, ("start", 20))
    earlier = datetime.fromisoformat("2026-03-19T23:00:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: earlier)
    assert run(capsys, "show", "EX-1")[1].endswith("1 working day so far.")


@pytest.mark.parametrize(("what", "about"), [("block", {}), ("pause", {"by": "user"})])
def test_a_stop_that_is_tomorrow_here_still_shows(root, capsys, monkeypatch, what, about):
    happened(root, ADDED, STARTED, (what, 20, {"why": "x", **about}))
    earlier = datetime.fromisoformat("2026-03-19T23:00:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: earlier)
    assert run(capsys, "show", "EX-1")[1].endswith("9 working days so far.")


def test_what_was_cleared_is_said(root, capsys):
    happened(root, ADDED, DUE, ("due", 11, {"why": "x"}), ("note", 11, {"text": "y"}))
    happened(root, ("note", 12), ("start", 12), ("close", 13))
    said = [line.partition(" (")[0] for line in run(capsys, "show", "EX-1")[-6:]]
    assert said[1:] == [
        "3. Wed 2026-03-11 due, cleared: x",
        "4. Wed 2026-03-11 note, text y",
        "5. Thu 2026-03-12 note, cleared",
        "6. Thu 2026-03-12 start",
        "7. Fri 2026-03-13 close",
    ]
    assert run(capsys, "list", "--all")[2] == "| EX-1 | Export | closed |  |  |"


def test_the_edges_of_what_is_allowed(root):
    far = march(20) + events.FARTHEST
    card = happened(root, ADDED, ("due", 10, {"date": march(10)}), ("plan", 10, {"deploy": far}))
    assert (card.due, card.plan["deploy"]) == (march(10), far)
    assert happened(root, ("estimate", 10, {"hours": 10_000})).estimates[0][1] == 10_000
    with pytest.raises(cards.CardError, match="more than 5 years"):
        happened(root, ("plan", 10, {"deploy": far + timedelta(1)}))


def test_a_card_reopened_the_day_it_closed_keeps_every_day(root, capsys):
    happened(root, ADDED, STARTED, ("close", 11), ("reopen", 11, {"why": "x"}))
    assert "9 working days so far" in run(capsys, "show", "EX-1")[1]


def test_time_blocked_before_it_started_is_not_counted(root, capsys):
    happened(root, ADDED, ("block", 9, {"why": "x"}), ("resume", 10), ("start", 12))
    assert run(capsys, "show", "EX-1")[1].endswith("Thu 2026-03-12: 7 working days so far.")


def test_none_clears_a_date_and_a_plan(root, capsys):
    run(capsys, "add", "EX-1", "Export")
    run(capsys, "due", "EX-1", "2026-03-24")
    assert "isn't known" in str(run(capsys, "due", "EX-1", "none", "--why", "x"))
    run(capsys, "plan", "EX-1", "--start", "2026-03-23", "--step", "2026-03-24 x")
    said = run(capsys, "plan", "EX-1", "--start", "none", "--step", "none")
    assert "Planned start" not in str(said)
    assert run(capsys, "show", "EX-1")[-1] == (
        "5. Fri 2026-03-20 plan, start cleared, steps cleared"
    )


def test_a_date_on_a_day_off_is_said(root, capsys):
    run(capsys, "add", "EX-1", "Export")
    said = run(capsys, "due", "EX-1", "2026-03-21")
    assert said[-1] == "It's due on Sat 2026-03-21, which isn't a working day."
    said = run(capsys, "plan", "EX-1", "--deploy", "2026-03-22", "--start", "2026-03-23")
    assert said[-1] == "It deploys on Sun 2026-03-22, which isn't a working day."


def test_the_list_is_by_due_date(root, capsys):
    assert run(capsys, "list") == ["There are no open cards."]
    assert run(capsys, "list", "--all") == ["There are no cards."]
    for card in ("EX-1", "EX-2", "EX-3", "EX-4"):
        run(capsys, "add", card, f"Card | {card}")
    run(capsys, "due", "EX-3", "2026-03-24")
    run(
        capsys,
        "plan",
        "EX-3",
        "--due",
        "2026-03-26",
        "--step",
        "2026-03-23 PR",
        "--step",
        "2026-03-24 x",
    )
    run(capsys, "plan", "EX-2", "--due", "2026-03-25")
    run(capsys, "close", "EX-1")
    rows = run(capsys, "list")
    assert rows[0] == "| Card | Title | State | Due | Next |"
    assert rows[1] == "| --- | --- | --- | --- | --- |"
    assert rows[2:] == [
        "| EX-3 | Card \\| EX-3 | not started | Tue 2026-03-24, proposed Thu 2026-03-26 |"
        " Mon 2026-03-23 PR |",
        "| EX-2 | Card \\| EX-2 | not started | proposed Wed 2026-03-25 |  |",
        "| EX-4 | Card \\| EX-4 | not started |  |  |",
    ]
    assert run(capsys, "list", "--all")[-1].startswith("| EX-1 | Card \\| EX-1 | closed |")


@pytest.mark.parametrize(
    ("args", "problem"),
    [
        (["show", "EX-9"], "EX-9 isn't in worklog yet"),
        (["add", "EX-9", "x", "--kind", "nope"], "no kind of card called nope, only feature"),
        (["add", "EX-9", "x", "--on", "monday"], "'monday' isn't a date"),
        (["due", "EX-1", "none", "--on", "none"], "'none' isn't a date"),
        (["estimate", "EX-1", "lots"], "'lots' isn't a number of hours"),
        (["estimate", "EX-1", "inf"], "has to be hours"),
        (["estimate", "EX-1", "3", "--draft", "1/2"], "three numbers"),
        (["undo", "EX-1", "1" * 5000, "--why", "x"], "isn't an event's number"),
        (["undo", "EX-1", "last", "--why", "x"], "'last' isn't an event's number"),
        (["plan", "EX-1", "--step", "2026-03-23"], "isn't a step, such as"),
        (["plan", "EX-1", "--step", "soon PR"], "'soon' isn't a date"),
    ],
)
def test_what_cannot_be_recorded_is_said(root, capsys, args, problem):
    happened(root, ADDED)
    assert problem in refused(capsys, *args)


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["what", "EX-1"],
        ["show"],
        ["show", "EX-1", "--all"],
        ["list", "--why", "x"],
        ["add", "EX-1"],
        ["start", "EX-1", "now"],
        ["start", "EX-1", "--agreed"],
        ["pause", "EX-1", "--by", "user", "--agreed", "--why", "x"],
        ["due", "EX-1", "2026-03-24", "--agreed", "--not-agreed"],
        ["start", "EX-1", "--on"],
        ["start", "EX-1", "--on", "2026-03-10", "--on", "2026-03-11"],
        ["start", "EX-1", "--soon"],
        ["due", "EX-1", "none", "--why", "--agreed"],
        ["block", "EX-1", "--why", "--on", "2026-03-10"],
        ["close", "EX-1", "--dropped", "--dropped"],
    ],
)
def test_a_wrong_command_shows_how(root, capsys, args):
    happened(root, ADDED)
    assert cli.main(["card", *args]) == 2
    assert "worklog card add CARD TITLE" in capsys.readouterr().err


def test_a_card_taken_back_is_said(root, capsys):
    run(capsys, "add", "EX-1", "Export")
    said = run(capsys, "undo", "EX-1", "1", "--why", "x")
    assert said == ["EX-1 isn't in worklog any more."]


def test_an_edit_of_only_a_field_from_a_later_version_is_read(root, capsys):
    happened(root, ("add", 9, {"title": "Export"}))
    path = root / "cards" / "EX-1.jsonl"
    row = {**json.loads(path.read_text()), "number": 2, "what": "edit", "size": "big"}
    del row["title"]
    with path.open("a") as out:
        out.write(json.dumps(row) + "\n")
    assert run(capsys, "show", "EX-1")[0] == "EX-1: Export"


def test_a_kind_that_is_gone_is_still_shown(root, capsys):
    happened(root, ("add", 9, {"title": "Export", "kind": "old-kind"}))
    assert run(capsys, "show", "EX-1")[0] == "EX-1: Export (old-kind)"
    assert run(capsys, "edit", "EX-1", "--title", "Import")[0] == "EX-1: Import (old-kind)"


def test_without_a_data_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "none"))
    assert cli.main(["card", "list"]) != 0
    assert capsys.readouterr().out == ""


def test_every_event_has_a_command_and_a_way_to_apply():
    assert set(card_commands.COMMANDS) == set(cards.REQUIRED)
    assert set(cards.APPLY) == set(cards.REQUIRED) - {"undo"}


def test_a_number_setting(root):
    (root / "settings.toml").write_text("buffer = 2\ncard_hours = 4.5\n")
    settings = config.load()
    assert settings.problems == []
    assert settings.settings["buffer"].value == 2
    (root / "settings.toml").write_text(f"buffer = 1{'0' * 400}\n")
    assert "buffer has to be a number" in config.load().problems[0]
    (root / "settings.toml").write_text("buffer = nan\ncard_hours = true\n")
    settings = config.load()
    assert [problem.partition(": ")[2] for problem in settings.problems] == [
        "buffer has to be a number",
        "card_hours has to be a number",
    ]
    assert (settings.settings["buffer"].value, settings.settings["card_hours"].value) == (1.6, 4)
