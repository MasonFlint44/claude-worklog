"""The data folder's format: making one, its versions, where a session may write, the lock."""

import json
import subprocess
import sys
import textwrap
from datetime import date, datetime
from pathlib import Path

import pytest

import sample_data
from worklog import cli, config, data, entries, guide, plans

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


def add(root, time="10:00", session="s1"):
    now = datetime.fromisoformat(f"2026-03-10T{time}:00-05:00")
    return entries.add(root, session, "typed", "/work", now)


# ---- making one ----


def test_a_new_folder_is_private_and_at_the_current_versions(root):
    assert data.versions(root) == data.KINDS
    assert root.stat().st_mode & 0o077 == 0


def test_making_one_keeps_what_is_there(tmp_path):
    (tmp_path / "recording.toml").write_text('on = false\nignored = ["/private"]\n')
    data.create(tmp_path)
    assert "/private" in (tmp_path / "recording.toml").read_text()
    with pytest.raises(data.DataError, match="already set up"):
        data.create(tmp_path)


@pytest.mark.parametrize(
    "text", ["", "[1]", '{"entries": "1"}', '{"entries": true}', '{"entries": 0}', "{"]
)
def test_a_damaged_format_file_is_said(root, text):
    (root / "format.json").write_text(text)
    with pytest.raises(data.DataError, match="couldn't read"):
        data.folder(root, "entries", adding=True)


# ---- versions ----


def test_a_kind_that_is_not_listed_is_at_version_1(root):
    (root / "format.json").write_text("{}")
    assert data.folder(root, "entries") == root / "entries"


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


def test_a_folder_behind_is_neither_read_nor_written(root, monkeypatch):
    monkeypatch.setitem(data.KINDS, "entries", 2)
    update(root, entries=1)
    with pytest.raises(data.DataError, match="need migrating"):
        add(root)
    assert not (root / "entries").exists()


def test_an_older_session_does_not_read_newer_settings(root):
    (root / "settings.toml").write_text('day_starts = "04:00"\n')
    assert config.load().settings["day_starts"].value == "04:00"
    update(root, settings=2)
    loaded = config.load()
    assert loaded.settings["day_starts"].owner == "default"
    assert "a newer worklog has updated the settings" in loaded.problems[0]
    assert "restart this session" in guide.text("daily-plan")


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
    assert problems == []
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "one"))
    assert cli.main(["plan", "2026-03-11"]) == 0
    assert "dropped 12:35" in capsys.readouterr().out
