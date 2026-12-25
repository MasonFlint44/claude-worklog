"""Records: `worklog decision`, `worklog lesson`, `worklog track-record`, `worklog one-on-one`.

Today is Friday 2026-03-20."""

import json
from datetime import date, datetime

import pytest

from worklog import cli, clock, data, record_commands, records

ADDS = {
    "decision": ("CSV only", "--by", "Sam"),
    "lesson": ("Check it", "--happened", "It broke"),
    "track-record": ("delivered", "The fix"),
    "one-on-one": ("Robin", "Liked it"),
}
KINDS = pytest.mark.parametrize("kind", ADDS)


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    today_is(monkeypatch, "2026-03-20")
    return tmp_path / "log"


def today_is(monkeypatch, day):
    moment = datetime.fromisoformat(f"{day}T10:00:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: moment)


def run(capsys, *args):
    """The command's lines, which it has to have worked for."""
    assert cli.main(list(args)) == 0, capsys.readouterr().err
    out, err = capsys.readouterr()
    assert err == ""
    return out.splitlines()


def saved(root):
    return {path.name: path.read_bytes() for path in (root / "records").glob("*")}


def refused(capsys, root, *args, code=1):
    """Why it was refused, with nothing saved."""
    before = saved(root)
    assert cli.main(list(args)) == code
    out, err = capsys.readouterr()
    assert out == ""
    assert saved(root) == before
    return err


def add(capsys, kind, *more):
    return run(capsys, kind, "add", *ADDS[kind], *more)


def decide(capsys, *more, on="2026-03-10"):
    return add(capsys, "decision", "--on", on, *more)


# ---- decisions ----


def test_a_decision_from_start_to_end(root, capsys):
    said = run(
        capsys,
        *("decision", "add", "CSV  only", "--by", "Sam", "--card", "EX-1", "--on", "2026-03-10"),
        *("--link", "https://example.com/1", "--why", "It's enough."),
    )
    assert said == [
        "1. CSV only (EX-1)",
        "- Decided Tue 2026-03-10 by Sam.",
        "- Why: It's enough.",
        "- Link: https://example.com/1",
    ]
    said = run(capsys, "decision", "change", "1", "CSV and Excel", "--by", "me")
    assert said == [
        "1. CSV and Excel (EX-1)",
        "- Decided Fri 2026-03-20 by you.",
        "- Link: https://example.com/1",
        "- Until Fri 2026-03-20 it was: CSV only (by Sam)",
    ]
    said = run(capsys, "decision", "end", "1", "--why", "Exports are gone.")
    assert said[2] == "- Ended Fri 2026-03-20: Exports are gone."
    assert run(capsys, "decision", "list") == ["No decisions are in force."]
    assert run(capsys, "decision", "list", "--all")[2:] == [
        "| 1 | CSV and Excel (EX-1) | Fri 2026-03-20 by you | ended Fri 2026-03-20 |"
    ]


def test_the_ones_it_was_before_are_the_latest_first(root, capsys):
    decide(capsys)
    run(capsys, "decision", "change", "1", "Excel", "--by", "Sam", "--on", "2026-03-12")
    said = run(capsys, "decision", "change", "1", "Both", "--by", "Ada", "--on", "2026-03-13")
    assert said[2:] == [
        "- Until Fri 2026-03-13 it was: Excel (by Sam)",
        "- Until Thu 2026-03-12 it was: CSV only (by Sam)",
    ]


def test_a_decision_is_in_force_through_its_last_day(root, capsys, monkeypatch):
    said = decide(capsys, "--until", "2026-03-20")
    assert said[2] == "- In force until Fri 2026-03-20, that day included."
    assert "Fri 2026-03-20, that day included |" in run(capsys, "decision", "list")[2]
    today_is(monkeypatch, "2026-03-21")
    assert run(capsys, "decision", "list") == ["No decisions are in force."]
    assert "- Ended Fri 2026-03-20: that was its last day" in run(capsys, "decision", "show", "1")


def test_a_decision_that_ended_by_itself_can_change(root, capsys):
    decide(capsys, "--until", "2026-03-12")
    change = ("decision", "change", "1", "Excel", "--by", "Sam", "--until")
    assert "it would end on 2026-03-12, before" in refused(capsys, root, *change, "2026-03-12")
    assert "In force until Wed 2026-04-01" in run(capsys, *change, "2026-04-01")[2]


def test_a_decision_until_a_card_is_closed(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    assert decide(capsys, "--until", "ex-1")[2] == "- In force until EX-1 is closed."
    run(capsys, "card", "close", "EX-1", "--on", "2026-03-19")
    assert "- Ended Thu 2026-03-19: EX-1 was closed" in run(capsys, "decision", "show", "1")
    run(capsys, "card", "reopen", "EX-1", "--why", "Not done.")
    assert len(run(capsys, "decision", "list")) == 3


def test_a_decision_until_something_happens(root, capsys):
    said = decide(capsys, "--until", "the pilot is over.")
    assert said[2:] == [
        "- In force until the pilot is over.",
        '- When that happens: `worklog decision end 1 --why "…"`.',
    ]
    # A card that worklog doesn't have can't end it either.
    assert "decision end 2" in decide(capsys, "--until", "EX-9")[3]
    said = run(capsys, "decision", "end", "1", "--why", "It is.")
    assert said[2:] == ["- Ended Fri 2026-03-20: It is."]


def test_a_mistyped_day_is_not_something_that_happens(root, capsys):
    problem = refused(capsys, root, "decision", "add", "x", "--by", "Sam", "--until", "2026-02-30")
    assert "'2026-02-30' isn't a date" in problem


def test_a_new_decision_has_an_end_of_its_own(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    decide(capsys, "--until", "EX-1", "--card", "EX-1")
    run(capsys, "card", "close", "EX-1")
    said = run(capsys, "decision", "change", "1", "Excel", "--by", "Sam")
    assert said == [
        "1. Excel (EX-1)",
        "- Decided Fri 2026-03-20 by Sam.",
        "- Until Fri 2026-03-20 it was: CSV only (by Sam)",
        "The one before had an end and this one has none; if it should, use"
        " `worklog decision edit 1 --until END`.",
    ]
    assert len(run(capsys, "decision", "list")) == 3
    said = run(capsys, "decision", "edit", "1", "--until", "2026-04-01")
    assert not any("The one before" in line for line in said)
    said = run(capsys, "decision", "change", "1", "Text", "--by", "Sam", "--until", "2026-04-02")
    assert not any("The one before" in line for line in said)
    run(capsys, "decision", "undo", "1", "4", "--why", "x")
    run(capsys, "decision", "undo", "1", "3", "--why", "x")
    # Nor does the old end come back when a change between them is undone.
    run(capsys, "decision", "change", "1", "Both", "--by", "Sam")
    said = run(capsys, "decision", "undo", "1", "2", "--why", "x")
    assert not any("Ended" in line for line in said)


@pytest.mark.parametrize("closed", ["2026-03-12", "2026-03-20"])
def test_a_decision_cannot_be_over_when_it_is_made(root, capsys, closed):
    run(capsys, "card", "add", "EX-1", "Export")
    run(capsys, "card", "close", "EX-1", "--on", closed)
    over = (
        f"it would already be over: EX-1 was closed on {closed}, and it was decided on 2026-03-20"
    )
    add_it = ("decision", "add", "CSV", "--by", "Sam")
    assert over in refused(capsys, root, *add_it, "--until", "EX-1")
    run(capsys, *add_it)
    change = ("decision", "change", "1", "Excel", "--by", "Sam")
    assert over in refused(capsys, root, *change, "--until", "EX-1")
    assert over in refused(capsys, root, "decision", "edit", "1", "--until", "EX-1")


def test_an_edit_of_something_else_leaves_the_end(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    decide(capsys, "--until", "EX-1")
    edit = ("decision", "edit", "1", "--text")
    assert run(capsys, *edit, "CSV")[2] == "- In force until EX-1 is closed."
    run(capsys, "card", "close", "EX-1", "--on", "2026-03-09")  # before it was decided
    assert run(capsys, *edit, "CSV files")[2] == "- Ended Mon 2026-03-09: EX-1 was closed"


def test_one_written_down_late_can_be_over(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    run(capsys, "card", "close", "EX-1", "--on", "2026-03-12")
    for on in ("2026-03-10", "2026-03-12"):
        said = decide(capsys, "--until", "EX-1", on=on)
        assert said[2] == "- Ended Thu 2026-03-12: EX-1 was closed"
    assert run(capsys, "decision", "edit", "1", "--text", "CSV")[0] == "1. CSV"


def test_a_decision_can_be_for_one_day(root, capsys):
    assert (
        "In force until Fri 2026-03-20"
        in decide(capsys, "--until", "2026-03-20", on="2026-03-20")[2]
    )


def test_an_edit_corrects_the_reason_for_a_decision(root, capsys):
    decide(capsys, "--why", "x")
    assert run(capsys, "decision", "edit", "1", "--text", "CSV")[2] == "- Why: x"
    said = run(capsys, "decision", "edit", "1", "--reason", "It's enough.", "--why", "typo")
    assert said[2:] == ["- Why: It's enough."]
    assert len(run(capsys, "decision", "edit", "1", "--reason", "none")) == 2


def test_an_end_is_within_five_years(root, capsys):
    args = ("decision", "add", "x", "--by", "Sam", "--until", "2036-01-01")
    assert "more than 5 years" in refused(capsys, root, *args)


def test_the_ones_that_have_ended_come_last(root, capsys):
    for _ in range(3):
        decide(capsys)
    run(capsys, "decision", "end", "1", "--why", "x")
    said = run(capsys, "decision", "list", "--all")[2:]
    assert [line[2] for line in said] == ["2", "3", "1"]


def test_a_card_two_decisions_wait_for_is_said_once(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    decide(capsys, "--until", "EX-1")
    decide(capsys, "--until", "EX-1")
    (root / "cards" / "EX-1.jsonl").write_text("nonsense\n")
    assert cli.main(["decision", "list"]) == 1
    assert len(capsys.readouterr().err.splitlines()) == 1


def test_one_end_takes_the_place_of_another(root, capsys):
    decide(capsys, "--until", "2026-04-01")
    said = run(capsys, "decision", "edit", "1", "--until", "the pilot is over")
    assert said[2] == "- In force until the pilot is over."
    said = run(capsys, "decision", "edit", "1", "--until", "none")
    assert not any("In force" in line for line in said)


def test_a_card_that_cannot_be_read_ends_nothing(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    decide(capsys, "--until", "EX-1")
    (root / "cards" / "EX-1.jsonl").write_text("nonsense\n")
    assert cli.main(["decision", "list"]) == 1
    out, err = capsys.readouterr()
    assert "| CSV only |" in out
    assert "couldn't read line 1" in err
    add_it = ("decision", "add", "x", "--by", "Sam")
    assert "couldn't read line 1" in refused(capsys, root, *add_it, "--until", "EX-1")
    run(capsys, *add_it)
    run(capsys, "decision", "edit", "1", "--text", "CSV for now")


def test_a_change_that_says_it_has_no_end_is_not_asked_about_it(root, capsys):
    decide(capsys, "--until", "2026-04-01")
    said = run(capsys, "decision", "change", "1", "Excel", "--by", "Sam", "--until", "none")
    assert said[0] == "1. Excel"
    assert not any("The one before" in line for line in said)


def test_a_decision_is_kept_while_cards_are_migrated(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    decide(capsys, "--until", "EX-1")
    (root / "migrate" / "cards-1-x").mkdir(parents=True)
    assert cli.main(["decision", "list"]) == 1
    out, err = capsys.readouterr()
    assert "| CSV only |" in out
    assert "being migrated" in err
    run(capsys, "decision", "change", "1", "Excel", "--by", "Sam")


def test_what_happened_is_in_order(root, capsys):
    decide(capsys)
    run(capsys, "decision", "change", "1", "Excel", "--by", "Sam", "--on", "2026-03-12")
    change = ("decision", "change", "1", "Both", "--by", "Sam", "--on")
    assert "2026-03-11 is before 2026-03-12" in refused(capsys, root, *change, "2026-03-11")
    end = ("decision", "end", "1", "--why", "x", "--on")
    assert "is before 2026-03-12" in refused(capsys, root, *end, "2026-03-11")
    run(capsys, *change, "2026-03-12")


def test_a_change_changes_something(root, capsys):
    decide(capsys)
    problem = refused(capsys, root, "decision", "change", "1", "CSV only", "--by", "Ada")
    assert "1 already says that" in problem


def test_nothing_happens_after_the_end(root, capsys):
    decide(capsys)
    run(capsys, "decision", "end", "1", "--why", "x")
    problem = refused(capsys, root, "decision", "edit", "1", "--text", "y")
    assert "1 was ended on 2026-03-20; undo that, or add a new one" in problem
    run(capsys, "decision", "undo", "1", "2", "--why", "x")
    run(capsys, "decision", "edit", "1", "--text", "y")


def test_an_edit_of_a_change_goes_before_it(root, capsys):
    decide(capsys)
    run(capsys, "decision", "change", "1", "Exel", "--by", "Sam")
    run(capsys, "decision", "edit", "1", "--text", "Excel")
    undo = ("decision", "undo", "1", "2", "--why", "x")
    assert "event 3 corrected that; undo it first" in refused(capsys, root, *undo)
    run(capsys, "decision", "undo", "1", "3", "--why", "x")
    assert run(capsys, *undo)[:2] == ["1. CSV only", "- Decided Tue 2026-03-10 by Sam."]


def test_a_change_can_be_undone_after_another(root, capsys):
    decide(capsys)
    run(capsys, "decision", "edit", "1", "--text", "CSV")  # from before, so it doesn't matter
    run(capsys, "decision", "change", "1", "Excel", "--by", "Sam")
    run(capsys, "decision", "change", "1", "Both", "--by", "Sam")
    said = run(capsys, "decision", "undo", "1", "3", "--why", "x")
    assert said[0] == "1. Both"
    assert said[2:] == ["- Until Fri 2026-03-20 it was: CSV (by Sam)"]


def test_a_change_there_and_back_can_be_undone(root, capsys):
    decide(capsys)
    run(capsys, "decision", "change", "1", "Excel", "--by", "Sam")
    run(capsys, "decision", "change", "1", "CSV only", "--by", "Sam")
    assert run(capsys, "decision", "undo", "1", "2", "--why", "x")[0] == "1. CSV only"


# ---- lessons ----


def test_a_lesson_until_it_has_been_shared(root, capsys):
    said = add(capsys, "lesson", "--share", "retro", "--share", "1:1", "--on", "2026-03-10")
    assert said == [
        "1. Check it",
        "- Learned Tue 2026-03-10.",
        "- What happened: It broke",
        "- Nothing has changed because of it yet.",
        "- Still to share in: retro, 1:1",
    ]
    assert "| nothing yet | retro, 1:1 |" in run(capsys, "lesson", "list", "--to-share")[2]
    run(capsys, "lesson", "shared", "1", "Retro")
    run(capsys, "lesson", "edit", "1", "--changed", "A test")
    said = run(capsys, "lesson", "shared", "1", "1:1")
    assert said[3:] == [
        "- What changed: A test",
        "- Shared Fri 2026-03-20 in: Retro",
        "- Shared Fri 2026-03-20 in: 1:1",
    ]
    assert run(capsys, "lesson", "list", "--to-share") == ["There are no such lessons."]
    assert "already shared in retro" in refused(capsys, root, "lesson", "shared", "1", "retro")
    early = ("lesson", "shared", "1", "wiki", "--on", "2026-03-09")
    assert "before 2026-03-10" in refused(capsys, root, *early)


def test_a_lesson_that_will_not_be_shared(root, capsys):
    add(capsys, "lesson", "--share", "retro")
    said = run(capsys, "lesson", "edit", "1", "--share", "none", "--why", "Everyone knows.")
    assert "share" not in "".join(said)
    run(capsys, "lesson", "edit", "1", "--changed", "A test")
    assert "Nothing has changed" in run(capsys, "lesson", "edit", "1", "--changed", "none")[3]


def test_a_lesson_needs_what_happened_unless_it_is_general(root, capsys):
    needs = "a lesson needs what happened, unless it's a general one"
    assert needs in refused(capsys, root, "lesson", "add", "Small steps")
    said = run(capsys, "lesson", "add", "Small steps", "--general")
    assert said == ["1. Small steps", "- Learned Fri 2026-03-20. It's a general one."]
    assert needs in refused(capsys, root, "lesson", "edit", "1", "--not-general")
    run(capsys, "lesson", "edit", "1", "--not-general", "--happened", "x")
    assert needs in refused(capsys, root, "lesson", "edit", "1", "--happened", "none")


def test_the_general_lessons(root, capsys):
    assert run(capsys, "lesson", "list") == ["There are no lessons."]
    add(capsys, "lesson")
    run(capsys, "lesson", "add", "Small steps", "--general")
    assert len(run(capsys, "lesson", "list")) == 4
    assert run(capsys, "lesson", "list", "--general")[2:] == [
        "| 2 | Small steps | Fri 2026-03-20 (general) |  |  |"
    ]


# ---- the track record ----


def test_the_track_record_is_by_type_and_day(root, capsys):
    line = ("track-record", "add")
    run(capsys, *line, "misses", "Late")
    run(capsys, *line, "delivered", "Second", "--on", "2026-03-12", "--card", "EX-1")
    said = run(
        capsys, *line, "delivered", "First", "--on", "2026-03-10", "--link", "https://example.com/1"
    )
    assert said == [
        "3. First",
        "- Delivered, Tue 2026-03-10.",
        "- Link: https://example.com/1",
    ]
    delivered = [
        "Delivered:",
        "- Tue 2026-03-10: First https://example.com/1 [3]",
        "- Thu 2026-03-12: Second (EX-1) [2]",
    ]
    misses = ["Misses:", "- Fri 2026-03-20: Late [1]"]
    show = ("track-record", "list")
    assert run(capsys, *show) == [*delivered, "", *misses]
    assert run(capsys, *show, "--type", "misses") == misses
    assert run(capsys, *show, "--from", "2026-03-20", "--to", "2026-03-20") == misses
    assert run(capsys, *show, "--to", "2026-03-12") == delivered
    nothing = run(capsys, *show, "--type", "quality")
    assert nothing == ["The track record has nothing for that yet."]


def test_a_type_that_is_not_there(root, capsys):
    assert run(capsys, "track-record", "list") == ["The track record has nothing yet."]
    problem = refused(capsys, root, "track-record", "add", "nope", "x")
    assert "the track record has no type nope, only delivered, quality" in problem
    assert "no type nope" in refused(capsys, root, "track-record", "list", "--type", "nope")
    add(capsys, "track-record")
    assert "no type nope" in refused(capsys, root, "track-record", "edit", "1", "--type", "nope")


def test_a_type_that_is_off_takes_nothing_new(root, capsys):
    (root / "tables").mkdir()
    (root / "tables" / "track-record.toml").write_text("[quality]\non = false\n")
    problem = refused(capsys, root, "track-record", "add", "quality", "x")
    assert "no type quality, only delivered, helping" in problem


def test_a_type_that_is_gone_still_shows(root, capsys):
    tables = root / "tables"
    tables.mkdir()
    (tables / "track-record.toml").write_text('[talks]\nname = "Talks"\ntext = "x"\n')
    run(capsys, "track-record", "add", "talks", "A talk")
    (tables / "track-record.toml").unlink()
    assert run(capsys, "track-record", "list") == ["talks:", "- Fri 2026-03-20: A talk [1]"]
    assert len(run(capsys, "track-record", "list", "--type", "talks")) == 2


# ---- 1:1s ----


def test_a_one_on_one(root, capsys):
    said = run(
        capsys, "one-on-one", "add", "Robin", "Liked  it", "More tests", "--on", "2026-03-10"
    )
    assert said == ["1. 1:1 with Robin, Tue 2026-03-10", "- Liked it", "- More tests"]
    said = run(capsys, "one-on-one", "note", "1", "Out in May")
    assert said[3:] == ["- Out in May"]
    happened = run(capsys, "one-on-one", "show", "1")[-2:]
    assert "lines Liked it; More tests (recorded" in happened[0]
    assert happened[1] == "2. Fri 2026-03-20 note, lines Out in May"
    assert run(capsys, "one-on-one", "undo", "1", "2", "--why", "x")[2:] == ["- More tests"]


def test_the_latest_one_on_one_is_first(root, capsys):
    assert run(capsys, "one-on-one", "list") == ["There are no 1:1s yet."]
    for who, on in (("Robin", "2026-03-10"), ("Sam", "2026-03-11"), ("robin", "2026-03-17")):
        run(capsys, "one-on-one", "add", who, "x", "--on", on)
    assert [line[:5] for line in run(capsys, "one-on-one", "list")[2:]] == [
        "| 3 |",
        "| 2 |",
        "| 1 |",
    ]
    assert run(capsys, "one-on-one", "list", "--with", "ROBIN")[2:] == [
        "| 3 | robin | Tue 2026-03-17 | 1 |",
        "| 1 | Robin | Tue 2026-03-10 | 1 |",
    ]
    assert "characters that aren't text" in refused(
        capsys, root, "one-on-one", "list", "--with", "\udce9"
    )
    assert run(capsys, "one-on-one", "list", "--with", "Ada") == ["There are no 1:1s with Ada yet."]


def test_a_one_on_one_is_written_up_once(root, capsys):
    add(capsys, "one-on-one")
    problem = refused(capsys, root, "one-on-one", "add", "robin", "x")
    assert "1:1 1 is already the one with Robin on 2026-03-20; add to it with" in problem
    run(capsys, "one-on-one", "add", "robin", "x", "--on", "2026-03-19")
    run(capsys, "one-on-one", "undo", "1", "1", "--why", "x")
    assert add(capsys, "one-on-one")[0].startswith("3. ")


# ---- all of them ----


@KINDS
def test_each_kind_has_its_own_numbers(root, capsys, kind):
    for other in ADDS:
        add(capsys, other)
    more = ("--on", "2026-03-19") if kind == "one-on-one" else ()
    assert add(capsys, kind, *more)[0].startswith("2. ")


@KINDS
def test_what_happened_is_shown(root, capsys, kind):
    add(capsys, kind, "--on", "2026-03-19")
    said = run(capsys, kind, "show", "1")
    assert said[-2] == "What happened:"
    assert said[-1].startswith("1. Thu 2026-03-19 add, ")
    assert said[-1].endswith("(recorded Fri 2026-03-20)")
    assert "there's no" in refused(capsys, root, kind, "show", "2")


def test_the_history_says_what_ends_it(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    decide(capsys, "--until", "EX-1", on="2026-03-20")
    run(capsys, "decision", "edit", "1", "--until", "the pilot is over")
    said = run(capsys, "decision", "show", "1")
    assert said[-2].endswith("text CSV only, by Sam, until closed: EX-1")
    assert said[-1] == "2. Fri 2026-03-20 edit, until the pilot is over"


@KINDS
def test_what_added_it_is_undone_last(root, capsys, kind):
    add(capsys, kind)
    more = ("note", "1", "x") if kind == "one-on-one" else ("edit", "1", "--text", "x")
    run(capsys, kind, *more)
    undo = (kind, "undo", "1", "1", "--why", "x")
    assert "undo everything else first" in refused(capsys, root, *undo)
    run(capsys, kind, "undo", "1", "2", "--why", "x")
    [gone] = run(capsys, *undo)
    assert gone.endswith("1 isn't there any more.")
    assert "there's no" in refused(capsys, root, kind, "show", "1")
    assert "adding 1 was undone, so add a new one" in refused(capsys, root, kind, *more)


@KINDS
def test_an_undo_needs_a_reason(root, capsys, kind):
    add(capsys, kind)
    assert "a reason" in refused(capsys, root, kind, "undo", "1", "1")


@pytest.mark.parametrize("kind", [kind for kind in ADDS if kind != "one-on-one"])
def test_an_edit_corrects_one_field_and_leaves_the_rest(root, capsys, kind):
    add(capsys, kind, "--link", "https://example.com/1", "--card", "EX-1")
    said = run(capsys, kind, "edit", "1", "--text", "New")
    assert said[0] == "1. New (EX-1)"
    assert "- Link: https://example.com/1" in said
    said = run(capsys, kind, "edit", "1", "--link", "none", "--card", "none")
    assert said[0] == "1. New"
    assert not any("Link" in line for line in said)
    assert "something to change" in refused(capsys, root, kind, "edit", "1", "--why", "x")


@pytest.mark.parametrize("link", ["example.com", "ftp://example.com", "https://a b"])
def test_a_link_is_one(root, capsys, link):
    args = ("track-record", "add", "delivered", "x", "--link", link)
    assert "isn't a link" in refused(capsys, root, *args)


def test_a_card_is_as_it_was_first_written(root, capsys):
    run(capsys, "card", "add", "EX-1", "Export")
    assert add(capsys, "track-record", "--card", "ex-1")[0] == "1. The fix (EX-1)"


@KINDS
def test_days_that_cannot_be(root, capsys, kind):
    args = (kind, "add", *ADDS[kind], "--on")
    assert "hasn't come yet" in refused(capsys, root, *args, "2026-03-21")
    assert "more than 5 years" in refused(capsys, root, *args, "2016-03-20")


@pytest.mark.parametrize(
    "args",
    [
        ("decision",),
        ("decision", "add"),
        ("decision", "add", "x", "y", "--by", "Sam"),
        ("decision", "change"),
        ("decision", "edit", "1", "--text", "x", "--on", "2026-03-20"),
        ("decision", "end", "1", "x"),
        ("decision", "shared", "1", "retro"),
        ("decision", "list", "--general"),
        ("decision", "show", "1", "--all"),
        ("decision", "add", "x", "--by"),
        ("lesson", "edit", "1", "--general", "--not-general"),
        ("lesson", "add", "x", "--not-general"),
        ("track-record", "add", "delivered"),
        ("track-record", "end", "1", "--why", "x"),
        ("one-on-one", "add", "Robin"),
        ("one-on-one", "edit", "1", "--text", "x"),
        ("one-on-one", "note", "1"),
    ],
)
def test_usage(root, capsys, args):
    assert "worklog decision add" in refused(capsys, root, *args, code=2)


@pytest.mark.parametrize(
    ("args", "problem"),
    [
        (("decision", "add", "x"), "`add` needs who made it"),
        (("decision", "add", " ", "--by", "Sam"), "`add` needs what it says"),
        (("decision", "end", "1"), "`end` needs a reason"),
        (("decision", "end", "x", "--why", "x"), "'x' isn't the number of a decision"),
        (("decision", "end", "9", "--why", "x"), "there's no decision 9"),
        (("decision", "undo", "1", "x", "--why", "x"), "'x' isn't an event's number"),
        (("decision", "undo", "1", "9", "--why", "x"), "there's no event 9"),
        (("one-on-one", "add", "Robin", "x", " "), "lines can't be empty"),
        (("lesson", "add", "x", "--general", "--share", ""), "share can't be empty"),
        (("decision", "add", "x", "--by", "Sam", "--until", "2026-03-19"), "it would end on"),
    ],
)
def test_what_cannot_be_recorded(root, capsys, args, problem):
    decide(capsys)
    assert problem in refused(capsys, root, *args)


def test_a_decision_has_one_end(root):
    with pytest.raises(records.EventError, match="one end"):
        records.check("decision", "edit", {"until": date(2026, 4, 1), "until_card": "EX-1"})


@KINDS
def test_a_line_that_cannot_be_read_stops_a_save_and_is_said(root, capsys, kind):
    add(capsys, kind)
    path = root / "records" / records.FILES[kind]
    path.write_text(path.read_text() + '{"time": "2026-03-20T10:00:00+00:00", "id": 1}\n')
    assert "couldn't read the event" in refused(capsys, root, kind, "add", *ADDS[kind])
    assert cli.main([kind, "list"]) == 1
    out, err = capsys.readouterr()
    assert "couldn't read the event" in err
    assert "1" in out


def test_a_history_that_does_not_fit_is_said(root, capsys):
    decide(capsys)
    path = root / "records" / "decisions.jsonl"
    row = json.loads(path.read_text())
    path.write_text(json.dumps({**row, "what": "end", "why": "x"}) + "\n")
    assert cli.main(["decision", "list"]) == 1
    assert "decisions.jsonl: 1: what added it is missing" in capsys.readouterr().err


def test_an_undo_of_something_later_is_said(root, capsys):
    decide(capsys)
    run(capsys, "decision", "undo", "1", "1", "--why", "x")
    path = root / "records" / "decisions.jsonl"
    path.write_text(path.read_text().replace('"number": 2', '"number": 0'))
    assert cli.main(["decision", "show", "1"]) == 1
    assert "event 0 undoes a later one" in capsys.readouterr().err


def test_a_broken_one_on_one_does_not_stop_another(root, capsys):
    add(capsys, "one-on-one")
    path = root / "records" / "one-on-ones.jsonl"
    path.write_text(path.read_text().replace('"add"', '"note"'))
    assert run(capsys, "one-on-one", "add", "Sam", "x")[0].startswith("2. ")


def test_a_field_from_a_later_version_is_left_out(root, capsys):
    decide(capsys)
    path = root / "records" / "decisions.jsonl"
    row = json.loads(path.read_text())
    path.write_text(json.dumps({**row, "mood": "good"}) + "\n")
    assert run(capsys, "decision", "show", "1")[0] == "1. CSV only"


def test_every_command_is_an_event(root):
    for kind, commands in record_commands.COMMANDS.items():
        assert set(commands) == set(records.FIELDS[kind].required)
