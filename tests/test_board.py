"""The board as last read: `worklog board`. Now is Friday 2026-03-20, 10:00."""

import io
import json
from datetime import datetime

import pytest

from worklog import board, cli, clock, data, files

CARDS = [
    {"card": "EX-1", "title": "Export", "status": "in progress", "due": "2026-03-27"},
    {"card": "EX-2", "title": "Import", "status": "Waiting", "due": None},
    {"card": "EX-3"},
]
AGAIN = "Before you quote a card, read it again on the board, or say when this was read."
UNSET = "Where the board is isn't set. Ask the user, and offer to set `board`."
NO_STATUS = (
    "The workflow has no status called Waiting; if it should, offer to add it to the statuses"
    " table."
)


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    now_is(monkeypatch, "2026-03-20T10:00")
    return tmp_path / "log"


def now_is(monkeypatch, text):
    moment = datetime.fromisoformat(text).astimezone()
    monkeypatch.setattr(clock, "now", lambda: moment)


def save(monkeypatch, capsys, cards=CARDS):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(cards)))
    return run(capsys, "save")


def run(capsys, *args):
    assert cli.main(["board", *args]) == 0, capsys.readouterr().err
    out, err = capsys.readouterr()
    assert err == ""
    return out.splitlines()


def refused(capsys, *args, code=1):
    assert cli.main(["board", *args]) == code
    out, err = capsys.readouterr()
    assert out == ""
    return err


def test_the_board_as_read(root, monkeypatch, capsys):
    assert save(monkeypatch, capsys) == ["Saved 3 cards.", NO_STATUS]
    assert run(capsys) == [
        "The board as read Fri 2026-03-20 10:00:",
        "| Card | Title | Status | Due |",
        "| --- | --- | --- | --- |",
        "| EX-1 | Export | in progress | Fri 2026-03-27 |",
        "| EX-2 | Import | Waiting | none |",
        "| EX-3 |  |  |  |",
        NO_STATUS,
        AGAIN,
        UNSET,
    ]


def test_a_card_that_changed_since(root, monkeypatch, capsys):
    save(monkeypatch, capsys)
    now_is(monkeypatch, "2026-03-21T09:30")
    assert run(capsys, "card", "ex-1", "--status", "Review") == [
        "EX-1: Export",
        "- Status: Review, as of Sat 2026-03-21 09:30",
        "- Due: Fri 2026-03-27, as of Fri 2026-03-20 10:00 (1 day ago)",
    ]
    run(capsys, "card", "EX-9", "--title", "New", "--due", "none")
    said = run(capsys)
    assert said[0] == (
        "The board as read Fri 2026-03-20 10:00 (1 day ago), with 2 cards changed or read again"
        " since:"
    )
    assert said[3] == "| EX-1 | Export | Review | Fri 2026-03-27 | status Sat 2026-03-21 09:30 |"
    assert said[4] == "| EX-2 | Import | Waiting | none |  |"
    assert said[6] == (
        "| EX-9 | New |  | none | title Sat 2026-03-21 09:30, due Sat 2026-03-21 09:30 |"
    )


def test_a_new_read_takes_the_place_of_the_last(root, monkeypatch, capsys):
    save(monkeypatch, capsys)
    run(capsys, "card", "EX-1", "--status", "Done")
    now_is(monkeypatch, "2026-03-20T15:00")
    assert save(monkeypatch, capsys, CARDS[:1]) == ["Saved 1 card."]
    said = run(capsys)
    assert said[0] == "The board as read Fri 2026-03-20 15:00:"
    assert said[3:5] == ["| EX-1 | Export | in progress | Fri 2026-03-27 |", AGAIN]
    assert len((root / "board" / "board.jsonl").read_text().splitlines()) == 1
    save(monkeypatch, capsys, [])
    assert run(capsys)[0] == "The board as read Fri 2026-03-20 15:00, with no cards."


def test_one_card(root, monkeypatch, capsys):
    (root / "settings.toml").write_text('card_link = "https://example.com/{card}"\n')
    save(monkeypatch, capsys)
    now_is(monkeypatch, "2026-03-22T10:00")
    assert run(capsys, "show", "ex-3") == [
        "EX-3",
        "- Status: not known",
        "- Due: not known",
        "- https://example.com/EX-3",
        "- In the read of the board Fri 2026-03-20 10:00 (2 days ago).",
        AGAIN,
    ]
    assert NO_STATUS in run(capsys, "show", "EX-2")
    gone = "EX-9 wasn't in the read of the board Fri 2026-03-20 10:00 (2 days ago)."
    assert run(capsys, "show", "EX-9") == [gone]


def test_before_the_first_read(root, capsys):
    text = 'board = "The tool, at example.com."\nboard_query = "Mine, not done."\n'
    (root / "settings.toml").write_text(text)
    how = ["The board: The tool, at example.com.", "The user's open cards: Mine, not done."]
    assert run(capsys) == ["It hasn't been read yet.", *how]
    assert run(capsys, "show", "EX-1") == ["It hasn't been read yet.", *how]
    assert "hasn't been saved yet" in refused(capsys, "card", "EX-1", "--status", "Done")
    assert not (root / "board").exists()


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("nope", "that isn't JSON"),
        ("{}", "have to be a list"),
        ('["EX-1"]', "have to be a list"),
        ('[{"title": "x"}]', "each card needs its id"),
        ('[{"card": " "}]', "a card's id can't be empty"),
        ('[{"card": true}]', "a card's id can't be empty"),
        ('[{"card": "EX-1", "status": {"name": "Done"}}]', "the status of EX-1 has to be text"),
        ('[{"card": "EX-1", "state": "x"}]', "a card has title, status, due, not state"),
        ('[{"card": "EX-1"}, {"card": "ex-1"}]', "ex-1 is in it twice"),
        ('[{"card": "EX-1", "due": "Friday"}]', "due date of EX-1 has to be like 2027-01-31"),
        ('[{"card": "EX-1", "due": 5}]', "due date of EX-1 has to be like 2027-01-31"),
    ],
)
def test_a_read_with_a_mistake_leaves_the_last_one(root, monkeypatch, capsys, text, problem):
    save(monkeypatch, capsys)
    before = (root / "board" / "board.jsonl").read_bytes()
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    assert problem in refused(capsys, "save")
    assert (root / "board" / "board.jsonl").read_bytes() == before


def test_what_a_board_has_is_kept(root, monkeypatch, capsys):
    """One odd card doesn't cost the rest of the read."""
    odd = [
        {"card": 12, "title": " a\tb\nc\x07 | \ud800", "status": "\x07 ", "due": None},
        {"card": "EX-2 ", "title": None, "status": None},
    ]
    assert save(monkeypatch, capsys, odd) == ["Saved 2 cards."]
    said = run(capsys)
    assert said[3:5] == ["| 12 | a b c \\| ? |  | none |", "| EX-2 |  |  |  |"]
    assert run(capsys, "show", "ex-2 ")[0] == "EX-2"
    run(capsys, "card", " ex-2", "--status", "\x07In  Progress")
    assert run(capsys)[4].startswith("| EX-2 |  | In Progress |  | status ")


def test_no_other_session_can_change_it_during_a_save(root, monkeypatch, capsys):
    write = files.write

    def locked_write(path, text):
        with pytest.raises(data.LockedError), data.locked(root, wait=0):
            pass
        write(path, text)

    monkeypatch.setattr(files, "write", locked_write)
    save(monkeypatch, capsys)
    assert (root / "board" / "board.jsonl").exists()


def test_a_change_that_cannot_be(root, monkeypatch, capsys):
    save(monkeypatch, capsys)
    assert "isn't a date" in refused(capsys, "card", "EX-1", "--due", "Friday")
    assert "can't be empty" in refused(capsys, "card", "EX-1", "--status", "")


def test_a_damaged_line_is_said_and_the_rest_shown(root, monkeypatch, capsys):
    save(monkeypatch, capsys, CARDS[:1])
    path = root / "board" / "board.jsonl"
    with path.open("a") as out:
        out.write('{"time": "2026-03-20T11:00:00+00:00", "what": "card", "card": 3}\n')
    assert cli.main(["board"]) == 1
    out, err = capsys.readouterr()
    assert "| EX-1 | Export |" in out
    assert "couldn't read the line at 2026-03-20 11:00" in err


def test_a_board_that_cannot_be_read(root, monkeypatch, capsys):
    (root / "board").mkdir()
    (root / "board" / "board.jsonl").write_text("nonsense\n")
    assert cli.main(["board"]) == 1
    out, err = capsys.readouterr()
    assert out.startswith("What was saved of the board can't be read.\n")
    assert "couldn't read line 1" in err
    assert "couldn't read line 1" in refused(capsys, "card", "EX-1", "--status", "Done")
    save(monkeypatch, capsys)
    assert run(capsys)[0].startswith("The board as read")


def test_a_change_with_no_read_before_it_is_a_problem(root):
    (root / "board").mkdir()
    line = {"time": "2026-03-20T11:00:00+00:00", "what": "card", "card": "EX-1"}
    (root / "board" / "board.jsonl").write_text(json.dumps(line) + "\n")
    problems = []
    assert board.read(root, problems) is None
    assert len(problems) == 1


@pytest.mark.parametrize(
    "args",
    [
        ("show",),
        ("save", "x"),
        ("save", "--status", "x"),
        ("card", "EX-1"),
        ("card", "--status", "x"),
        ("show", "EX-1", "--status", "x"),
        ("--status", "x"),
        ("nope",),
    ],
)
def test_used_wrong(root, capsys, args):
    assert "worklog board save" in refused(capsys, *args, code=2)
