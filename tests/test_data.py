"""The data folder's format: making one, its versions, where a session may write, the lock."""

import json
import subprocess
import sys
import textwrap
import threading
import time
from datetime import date, datetime
from pathlib import Path

import pytest

import sample_data
from worklog import (
    board,
    cards,
    cli,
    config,
    data,
    entries,
    files,
    follow_ups,
    guide,
    plans,
    records,
    reference,
)

LIB = Path(data.__file__).resolve().parents[1]
DAY = date(2026, 3, 10)


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    return tmp_path / "log"


def update(root, **versions):
    """What a migration to a later version leaves in format.json."""
    (root / "format.json").write_text(json.dumps({**data.KINDS, **versions}))


def add(root, clock="10:00", session="s1"):
    now = datetime.fromisoformat(f"2026-03-10T{clock}:00-05:00")
    return entries.add(root, session, "typed", "/work", now)


# ---- making one ----


def test_a_new_folder_is_private_and_at_the_current_versions(root):
    assert json.loads((root / "format.json").read_text()) == {"about": data.ABOUT, **data.KINDS}
    assert data.problems(root) == []
    assert root.stat().st_mode & 0o077 == 0
    with data.locked(root):
        assert (root / ".lock").stat().st_mode & 0o077 == 0
    assert (root / ".gitignore").read_text() == data.GITIGNORE.read_text()


def test_writing_through_a_link_changes_the_file_it_leads_to(tmp_path):
    (tmp_path / "dotfiles").mkdir()
    (tmp_path / "log").mkdir()
    real, link = tmp_path / "dotfiles" / "worklog.toml", tmp_path / "log" / "settings.toml"
    real.write_text("before")
    link.symlink_to("../dotfiles/worklog.toml")
    files.write(link, "after")
    assert link.is_symlink()
    assert real.read_text() == "after"


def test_a_write_that_fails_leaves_what_was_there(tmp_path, monkeypatch):
    path = tmp_path / "recording.toml"
    files.write(path, "before")

    def full(self, target):
        raise OSError("no space")

    monkeypatch.setattr(Path, "replace", full)
    with pytest.raises(OSError, match="no space"):
        files.write(path, "after")
    assert [(p.name, p.read_text()) for p in tmp_path.iterdir()] == [("recording.toml", "before")]


def test_making_one_keeps_what_is_there(tmp_path):
    (tmp_path / "recording.toml").write_text('on = false\nignored = ["/private"]\n')
    data.create(tmp_path)
    assert "/private" in (tmp_path / "recording.toml").read_text()
    with pytest.raises(data.DataError, match="already set up"):
        data.create(tmp_path)


@pytest.mark.parametrize(
    "text", ["", "[1]", '{"entries": "1"}', '{"entries": true}', '{"entries": 0}', "{"]
)
def test_a_damaged_format_file_is_said_and_entries_are_set_aside(root, text):
    (root / "format.json").write_text(text)
    assert add(root)
    assert (root / "migrate" / "entries-1" / "2026-03-10" / "s1.jsonl").exists()
    assert not (root / "entries").exists()
    assert "couldn't read" in data.problems(root)[0]
    with pytest.raises(data.DataError, match="couldn't read"):
        entries.read(root, DAY, "06:00", [])


def test_a_folder_that_is_not_set_up_is_left_alone(tmp_path):
    with pytest.raises(data.DataError, match="nothing is being recorded"):
        add(tmp_path)
    now = datetime.fromisoformat("2026-03-10T08:00-05:00")
    with pytest.raises(data.DataError, match="isn't set up"):
        plans.save(tmp_path, DAY, sample_data.PLAN, "06:00", now)
    assert list(tmp_path.iterdir()) == []


# ---- versions ----


def test_a_kind_that_is_not_listed_is_at_version_1(root):
    (root / "format.json").write_text("{}")
    assert data.folder(root, "entries") == root / "entries"


def test_what_else_is_in_the_format_file_is_ignored(root):
    """It's how a later version can keep more there without stopping this one."""
    later = {"entries": 1, "plans": "what?", "note": "x", "more": {"entries": 9}}
    (root / "format.json").write_text(json.dumps(later))
    assert add(root)
    assert len(entries.read(root, DAY, "06:00", [])) == 1


def test_an_older_session_adds_entries_in_its_own_folder(root):
    """It was open before the update, and doesn't know the new format."""
    assert add(root)
    update(root, entries=2)
    assert add(root, "11:00")
    old = root / "migrate" / "entries-1" / "2026-03-10" / "s1.jsonl"
    assert [json.loads(line)["time"][11:16] for line in old.read_text().splitlines()] == ["11:00"]
    assert len((root / "entries" / "2026-03-10" / "s1.jsonl").read_text().splitlines()) == 1
    with pytest.raises(data.DataError, match="restart this session"):
        entries.read(root, DAY, "06:00", [])


def test_only_the_kind_that_changed_is_affected(root):
    update(root, plans=2)
    add(root)
    assert len(entries.read(root, DAY, "06:00", [])) == 1
    with pytest.raises(data.DataError, match="a newer worklog has updated the plans"):
        plans.save(
            root, DAY, sample_data.PLAN, "06:00", datetime.fromisoformat("2026-03-10T08:00-05:00")
        )
    assert not (root / "plans").exists()


def test_an_updated_session_records_before_the_folder_is_migrated(root, monkeypatch):
    add(root)
    monkeypatch.setitem(data.KINDS, "entries", 2)
    assert add(root, "11:00")
    assert (root / "migrate" / "entries-2" / "2026-03-10" / "s1.jsonl").exists()
    assert len((root / "entries" / "2026-03-10" / "s1.jsonl").read_text().splitlines()) == 1
    with pytest.raises(data.DataError, match="need migrating"):
        entries.read(root, DAY, "06:00", [])


def test_entries_waiting_to_be_put_back_are_said_to_be_missing(root):
    update(root, entries=2)
    add(root)
    update(root, entries=1)
    problems = []
    assert entries.read(root, DAY, "06:00", problems) == []
    assert "they're missing here" in problems[0]


def test_an_older_session_does_not_read_newer_settings(root):
    (root / "settings.toml").write_text('day_starts = "05:00"\n')
    assert config.load().settings["day_starts"].value == "05:00"
    update(root, settings=2)
    loaded = config.load()
    assert loaded.settings["day_starts"].owner == "default"
    assert "a newer worklog has updated the settings" in loaded.problems[0]
    assert "restart this session" in guide.text("daily-plan")


def test_plans_and_settings_set_aside_cannot_be_used_until_they_are_back(root):
    """A migration was stopped partway: they'd look empty, and a save would be lost."""
    now = datetime.fromisoformat("2026-03-10T08:00:00").astimezone()
    plans.save(root, DAY, sample_data.PLAN, "06:00", now)
    (root / "settings.toml").write_text('day_starts = "04:00"\n')
    (root / "migrate" / "settings-1-x").mkdir(parents=True)
    (root / "plans").rename(root / "migrate" / "plans-1-x")
    (root / "settings.toml").rename(root / "migrate" / "settings-1-x" / "settings.toml")
    with pytest.raises(data.DataError, match="being migrated"):
        plans.save(root, DAY, sample_data.PLAN, "06:00", now)
    assert cli.main(["plan", "2026-03-10"]) == 1
    assert "the settings" in config.load().problems[0]
    assert "being migrated" in cli.session_text()
    assert add(root)
    problems = []
    assert len(entries.read(root, DAY, "06:00", problems)) == 1
    assert problems == []


def test_another_kind_with_a_longer_name_is_not_this_one(root):
    """An add-on's kinds can be called anything."""
    (root / "migrate" / "plans-team-1").mkdir(parents=True)
    assert data.problems(root) == []
    assert data.set_aside(root, "plans-team")


@pytest.mark.parametrize("name", ["format.json", "recording.toml"])
def test_a_file_nested_too_deeply_is_said(root, name):
    text = "[" * 100_000 if name == "format.json" else "on = " + "[" * 100_000
    (root / name).write_text(text)
    assert "Tell the user" in cli.session_text()


# ---- the lock ----


def test_a_lock_that_is_held_is_waited_for_then_said(root):
    with (
        data.locked(root),
        pytest.raises(data.DataError, match="locked for over"),
        data.locked(root, wait=0.05),
    ):
        pass
    with data.locked(root, wait=0):
        pass  # free again


def while_locked(root, waiting, change):
    """Start `waiting`, make a change while it waits for the lock, then let it go on."""
    failed = []

    def run():
        try:
            waiting()
        except Exception as error:
            failed.append(error)

    thread = threading.Thread(target=run)
    with data.locked(root):
        thread.start()
        time.sleep(0.1)
        change()
    thread.join()
    assert failed == []


def test_reading_waits_for_files_that_are_being_moved(root):
    add(root)
    found, problems = [], []
    while_locked(
        root,
        lambda: found.extend(entries.read(root, DAY, "06:00", problems)),
        lambda: (
            (root / "migrate").mkdir(),
            (root / "entries").rename(root / "migrate/entries-1-x"),
        ),
    )
    assert found == []
    assert "they're missing here" in problems[0]


def test_an_entry_that_waited_goes_where_the_format_now_says(root):
    while_locked(root, lambda: add(root), lambda: update(root, entries=2))
    assert (root / "migrate" / "entries-1").exists()
    assert not (root / "entries").exists()


def test_an_entry_that_waited_is_not_recorded_if_its_folder_is_now_ignored(root):
    ignore = 'on = true\nignored = ["/work"]\n'
    while_locked(root, lambda: add(root), lambda: (root / "recording.toml").write_text(ignore))
    assert entries.read(root, DAY, "06:00", []) == []


def test_a_plan_that_waited_counts_what_was_saved_meanwhile(root):
    now = datetime.fromisoformat("2026-03-10T08:00:00").astimezone()
    block = {"start": "09:00", "end": "10:00", "what": "Mine"}
    path = root / "plans" / "2026-03-10.jsonl"
    other = {"block": 1, "start": now.isoformat(), "end": now.isoformat(), "what": "Theirs"}
    save = {"time": now.isoformat(), "changes": [other]}
    while_locked(
        root,
        lambda: plans.save(root, DAY, [block], "06:00", now),
        lambda: files.append_lines(path, [save]),
    )
    blocks = plans.read(root, DAY, []).now()
    assert {number: b.what for number, b in blocks.items()} == {1: "Theirs", 2: "Mine"}


def test_the_wait_is_well_under_the_hooks_timeout():
    assert data.LOCK_WAIT < 5


def test_processes_writing_at_once_lose_nothing(root):
    code = textwrap.dedent("""
        import sys
        from datetime import datetime
        from pathlib import Path
        from worklog import entries
        now = datetime.fromisoformat("2026-03-10T10:00:00-05:00")
        for n in range(50):
            entries.add(Path(sys.argv[1]), "shared", "typed", "/work", now, n=n, by=sys.argv[2])
    """)
    env = {"PYTHONPATH": str(LIB), "HOME": str(root)}
    running = [
        subprocess.Popen([sys.executable, "-c", code, str(root), str(n)], env=env) for n in range(4)
    ]
    assert [process.wait() for process in running] == [0] * 4
    problems = []
    found = entries.read(root, DAY, "06:00", problems)
    assert problems == []
    assert len({(entry["n"], entry["by"]) for entry in found}) == 200


# ---- the sample ----


def test_the_sample_is_the_same_every_time_and_reads_cleanly(tmp_path, monkeypatch, capsys):
    for name in ("one", "two"):
        sample_data.make(tmp_path / name, date(2026, 3, 13))
    one, two = (
        {
            str(p.relative_to(tmp_path / n)): p.read_bytes()
            for p in (tmp_path / n).rglob("*.*")
            if p.is_file()
        }
        for n in ("one", "two")
    )
    assert one == two
    problems = []
    for day in sample_data.workdays(date(2026, 3, 13), sample_data.DAYS):
        assert entries.read(tmp_path / "one", day, sample_data.DAY_STARTS, problems)
        assert plans.read(tmp_path / "one", day, problems).now()
    found = {card.id: card.state for card in cards.read_all(tmp_path / "one", problems)}
    assert found == {"EX-12": "in progress", "EX-15": "blocked", "EX-20": "closed"}
    followed = follow_ups.read_all(tmp_path / "one", problems)
    assert [(item.kind, item.closed) for item in followed] == [
        ("wait", None),
        ("action", None),
        ("wait", date(2026, 3, 12)),
        ("action", None),
    ]
    kept = {kind: records.read_all(tmp_path / "one", kind, problems) for kind in records.FILES}
    assert [len(found) for found in kept.values()] == [2, 2, 2, 1]
    known = board.read(tmp_path / "one", problems)
    assert [card.about["status"] for card in known.cards.values()] == ["Review", "Waiting"]
    assert reference.with_notes(tmp_path / "one", problems) == ["export"]
    assert problems == []
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "one"))
    assert config.load().problems == []
    assert cli.main(["plan", "2026-03-11"]) == 0
    assert "dropped 12:35" in capsys.readouterr().out
