"""Entries: what's recorded and where, what never is, and files that are damaged."""

import json
import os
import time
from datetime import date, datetime

import pytest

from worklog import clock, config, data, entries, files, recording

DAY = date(2026, 3, 10)


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    return tmp_path / "log"


def at(time, day="2026-03-10", offset="-05:00"):
    return datetime.fromisoformat(f"{day}T{time}:00{offset}")


def add(root, folder="/work", now=None, session="s1", **about):
    return entries.add(root, session, "typed", str(folder), now or at("10:00"), **about)


def record(root, text):
    (root / "recording.toml").write_text(text)


# ---- what's recorded ----


def test_entries_come_back_in_order_from_every_session(root):
    add(root, now=at("11:00"), session="b", branch="café")
    add(root, now=at("10:00"), session="a", branch=None)
    add(root, now=at("10:30", offset="-06:00"), session="a")  # 11:30 here
    problems = []
    found = entries.read(root, DAY, "06:00", problems)
    assert [entry["session"] for entry in found] == ["a", "b", "a"]
    assert found[1]["branch"] == "café"
    assert "branch" not in found[0]
    assert problems == []


def test_no_entries_is_an_empty_day(root):
    problems = []
    assert entries.read(root, DAY, "06:00", problems) == []
    assert problems == []


@pytest.mark.parametrize(
    ("day_starts", "mine"),
    [
        ("06:00", ["06:00", "23:59", "00:30", "05:59"]),
        ("04:30", ["05:00", "06:00", "23:59", "00:30"]),
        ("00:00", ["00:10", "05:00", "06:00", "23:59"]),
    ],
)
def test_a_late_night_belongs_to_the_day_before(root, day_starts, mine):
    """Worked out on reading, so changing the setting sorts past nights too."""
    for early in ("00:10", "05:00", "06:00", "23:59"):
        add(root, now=at(early))
    for late in ("00:30", "05:59", "07:00"):
        add(root, now=at(late, "2026-03-11"))
    found = entries.read(root, DAY, day_starts, [])
    assert [f"{entry['time']:%H:%M}" for entry in found] == mine


def test_an_entry_goes_by_the_clock_where_it_was_made(root):
    """After midnight in Tokyo is still the morning before in Chicago."""
    add(root, now=at("14:00", offset="+09:00"))
    add(root, now=at("23:30", offset="+09:00"))
    add(root, now=at("07:00", "2026-03-11", offset="+09:00"))
    assert len(entries.read(root, DAY, "06:00", [])) == 2


def test_the_time_now_is_local(monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        assert f"{clock.now():%z}" == "+0900"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_recording_needs_no_settings(root):
    """It runs on every message, where looking add-ons up would take too long."""
    (root / "settings.toml").write_text("damaged")
    assert add(root) is True


@pytest.mark.parametrize("value", ['"25:00"', '"6:00"', '"12:00"', "6", '"06:00:00"'])
def test_a_day_start_that_is_no_morning_time_is_said(root, value):
    (root / "settings.toml").write_text(f"day_starts = {value}\n")
    loaded = config.load()
    assert 'day_starts has to be a time in quotes, such as "06:00"' in loaded.problems[0]
    assert loaded.settings["day_starts"].value == "06:00"


@pytest.mark.parametrize("session", ["", "../up", "a/b", ".hidden", "a b"])
def test_a_session_id_that_cannot_name_a_file_is_refused(root, session):
    with pytest.raises(ValueError, match="isn't a session id"):
        add(root, session=session)


def test_a_folder_name_that_is_not_text_is_kept(root):
    add(root, folder=os.fsdecode(b"/work/caf\xe9"))
    assert os.fsencode(entries.read(root, DAY, "06:00", [])[0]["folder"]) == b"/work/caf\xe9"


# ---- what never is ----


def test_nothing_is_recorded_while_recording_is_off(root):
    record(root, "on = false\nignored = []\n")
    assert add(root) is False
    assert not (root / "entries").exists()


def test_an_ignored_folder_and_everything_in_it_is_never_recorded(root, tmp_path):
    private = tmp_path / "private"
    (private / "app").mkdir(parents=True)
    (tmp_path / "link").symlink_to(private)
    record(root, f'on = true\nignored = ["{private}/", "/gone"]\n')
    for folder in (
        private,
        private / "app",
        private / "deleted" / "since",
        tmp_path / "link" / "app",
        f"{tmp_path}/other/../private",
        "/gone/app",
        "relative",
        "",
    ):
        assert add(root, folder) is False, folder
    assert add(root, tmp_path / "private-not") is True
    assert add(root, tmp_path) is True


def test_letter_case_does_not_get_around_it_on_a_mac(root, tmp_path):
    (tmp_path / "private").mkdir()
    if not (tmp_path / "PRIVATE").exists():
        pytest.skip("letter case counts in this file system")
    record(root, f'on = true\nignored = ["{tmp_path}/PRIVATE"]\n')
    assert add(root, tmp_path / "private" / "app") is False


def test_a_folder_ignored_through_a_link_is_ignored_where_it_is(root, tmp_path):
    (tmp_path / "real" / "app").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    record(root, f'on = true\nignored = ["{tmp_path}/link"]\n')
    assert add(root, tmp_path / "real" / "app") is False


def test_a_link_out_of_an_ignored_folder_is_ignored_too(root, tmp_path):
    (tmp_path / "private").mkdir()
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "private" / "diary").symlink_to(tmp_path / "elsewhere")
    record(root, f'on = true\nignored = ["{tmp_path}/private"]\n')
    assert add(root, tmp_path / "private" / "diary") is False
    assert add(root, tmp_path / "elsewhere") is True


def test_a_slow_folder_is_looked_up_without_the_lock(root, monkeypatch):
    record(root, 'on = true\nignored = ["/private"]\n')
    allows = recording.Recording.allows

    def checked(self, folder):
        with data.locked(root, wait=0):  # raises if it's held
            return allows(self, folder)

    monkeypatch.setattr(recording.Recording, "allows", checked)
    assert add(root) is True


def test_a_time_without_a_zone_is_refused(root):
    with pytest.raises(ValueError, match="no time zone"):
        add(root, now=datetime(2026, 3, 10, 10))


def test_a_home_folder_can_be_written_with_a_tilde(root, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    record(root, 'on = true\nignored = ["~/personal"]\n')
    assert add(root, tmp_path / "personal" / "x") is False


@pytest.mark.parametrize(
    "text",
    [
        "",
        "on = true",
        "ignored = []",
        'on = "yes"\nignored = []',
        'on = true\nignored = "/x"',
        'on = true\nignored = ["x"]',
        'on = true\nignored = [""]',
        "on = ",
        None,
    ],
)
def test_a_recording_file_that_cannot_be_used_stops_recording(root, text):
    """What's private isn't known then."""
    if text is None:
        (root / "recording.toml").unlink()
    else:
        record(root, text)
    with pytest.raises(data.DataError, match="nothing is being recorded"):
        add(root)
    assert not (root / "entries").exists()


def test_a_field_from_a_later_version_is_fine(root):
    record(root, "on = true\nignored = []\nquiet = true\n")
    assert recording.load(root).on


# ---- damaged files ----


def test_a_line_cut_off_by_a_crash_is_skipped_then_cleared(root):
    add(root)
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    whole = path.read_text()
    path.write_text(whole + '{"time": "2026-03-10T10:')
    problems = []
    assert len(entries.read(root, DAY, "06:00", problems)) == 1
    add(root, now=at("10:05"))
    assert len(entries.read(root, DAY, "06:00", problems)) == 2
    assert problems == []
    assert path.read_text().startswith(whole + '{"time": "2026-03-10T10:05:00')


def test_a_typo_in_the_last_line_is_said_and_never_removed(root):
    add(root)
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    typo = '{"time": "2026-03-10T10:01:00-05:00",}'
    path.write_text(path.read_text() + typo)
    problems = []
    assert len(entries.read(root, DAY, "06:00", problems)) == 1
    assert problems == [f"couldn't read line 2 of {path}"]
    add(root, now=at("10:05"))
    assert path.read_text().splitlines()[1] == typo
    assert len(entries.read(root, DAY, "06:00", [])) == 2


@pytest.mark.parametrize(
    "typo",
    ['{"time": "x", "text": "a { in it",}', '{"time": "2026-03-10T10:01:00-05:00", "a": "{"}'],
)
def test_braces_in_text_do_not_make_a_line_look_cut_off(root, typo):
    add(root)
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    path.write_text(path.read_text() + typo)
    add(root, now=at("10:05"))
    assert path.read_text().splitlines()[1] == typo


def test_a_line_cut_off_anywhere_is_known(root):
    line = json.dumps({"time": "x", "changes": [{"what": 'a }} \\" { "b"', "n": {"m": 1}}]})
    assert not files.cut_off(line.encode())
    assert all(files.cut_off(line[:end].encode()) for end in range(1, len(line)))


def test_a_cut_off_line_that_is_not_the_last_is_said(root):
    add(root)
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    path.write_text('{"time": "2026\n' + path.read_text())
    problems = []
    assert len(entries.read(root, DAY, "06:00", problems)) == 1
    assert problems == [f"couldn't read line 1 of {path}"]


def test_entries_in_the_same_second_are_different_lines(root):
    for _ in range(3):
        entries.add(root, "s1", "typed", "/work")
    [path] = (root / "entries").glob("*/s1.jsonl")
    assert len(set(path.read_text().splitlines())) == 3


def test_a_last_line_with_no_line_end_is_kept(root):
    add(root)
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    path.write_text(path.read_text().rstrip("\n"))
    add(root, now=at("10:05"))
    assert len(entries.read(root, DAY, "06:00", [])) == 2


@pytest.mark.parametrize(
    "line",
    ["not json", "[1]", '{"time": "noon"}', '{"time": 5}', '{"time": "2026-03-10T10:00:00"}'],
)
def test_any_other_damaged_line_is_said_and_the_rest_kept(root, line):
    add(root)
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    path.write_text(f"{line}\n\n{path.read_text()}")
    problems = []
    assert len(entries.read(root, DAY, "06:00", problems)) == 1
    assert problems == [f"couldn't read line 1 of {path}"]


def test_a_whole_last_line_with_a_bad_time_is_said(root):
    """It wasn't cut off, so it's a mistake like any other."""
    add(root)
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    path.write_text(path.read_text() + '{"time": "noon"}')
    problems = []
    assert len(entries.read(root, DAY, "06:00", problems)) == 1
    assert problems == [f"couldn't read line 2 of {path}"]


def test_an_entry_without_a_time_is_said(root):
    path = root / "entries" / "2026-03-10" / "s1.jsonl"
    files.append_lines(path, [{"kind": "typed"}])
    problems = []
    assert entries.read(root, DAY, "06:00", problems) == []
    assert "has no time" in problems[0]


def test_other_files_are_left_alone(root):
    add(root)
    (root / "entries" / "2026-03-10" / "notes.txt").write_text("x")
    problems = []
    assert len(entries.read(root, DAY, "06:00", problems)) == 1
    assert json.dumps(problems) == "[]"
