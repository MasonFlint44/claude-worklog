"""The worklog command: the data folder, the session-start text, add-ons and the launcher."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from worklog import addons, cli, paths

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin"
WORKLOG = PLUGIN / "bin" / "worklog"
ADDON = ROOT / "tests" / "fixtures" / "example-addon"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty home, with no WORKLOG_HOME and no XDG_STATE_HOME."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("WORKLOG_HOME", raising=False)
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(paths, "DEFAULT", tmp_path / ".local" / "share" / "worklog")
    return tmp_path


def run(*args, env=None, stdin=""):
    return subprocess.run(
        [str(WORKLOG), *args], input=stdin, capture_output=True, text=True, env=env
    )


# ---- the data folder ----


def test_no_data_folder_means_none(home):
    assert paths.data_folder() is None


def test_the_default_folder_is_used_when_it_exists(home):
    paths.DEFAULT.mkdir(parents=True)
    assert paths.data_folder() == paths.DEFAULT


def test_worklog_home_wins(home, monkeypatch):
    paths.DEFAULT.mkdir(parents=True)
    monkeypatch.setenv("WORKLOG_HOME", str(home / "elsewhere"))
    assert paths.data_folder() == home / "elsewhere"


# ---- the session-start text ----


def test_no_text_without_a_data_folder(home):
    assert cli.session_text() == ""


def test_text_names_the_data_folder_and_version(home):
    paths.DEFAULT.mkdir(parents=True)
    text = cli.session_text()
    assert str(paths.DEFAULT) in text
    assert cli.version() in text
    assert len(text) < cli.SESSION_TEXT_BUDGET


def test_text_does_not_name_add_ons_yet(home):
    """Add-ons' hooks run alongside worklog's, so their records may not exist yet."""
    paths.DEFAULT.mkdir(parents=True)
    record_addon(home, ADDON, session="s1")
    assert "example-addon" not in cli.session_text()


# ---- add-ons ----


def addon_hook_command() -> str:
    hooks = json.loads((ADDON / "hooks" / "hooks.json").read_text())
    return hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"]


def record_addon(home, root, session="s1", state_home=None):
    """Run the add-on's own hook command, as Claude Code would."""
    env = {"HOME": str(home), "PATH": os.environ["PATH"], "CLAUDE_PLUGIN_ROOT": str(root)}
    if session:
        env["CLAUDE_CODE_SESSION_ID"] = session
    if state_home:
        env["XDG_STATE_HOME"] = str(state_home)
    subprocess.run(["sh", "-c", addon_hook_command()], env=env, check=False)


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    return "s1"


def test_an_add_on_records_itself_for_its_session(home, session):
    record_addon(home, ADDON, session=session)
    assert addons.found() == {"example-addon": ADDON}


def test_another_sessions_add_ons_are_not_this_ones(home, session):
    """Each session has its own record, so sessions open at once don't overwrite each
    other, and an add-on turned off for a new session isn't found there."""
    record_addon(home, ADDON, session="s0")
    assert addons.found() == {}
    record_addon(home, ADDON, session=session)
    record_addon(home, ADDON, session="s2")
    assert addons.found() == {"example-addon": ADDON}


def test_without_a_session_id_the_hook_records_nothing(home):
    record_addon(home, ADDON, session=None)
    assert not (home / ".local" / "state" / "worklog").exists()


def test_outside_claude_code_the_latest_session_counts(home, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    other = home / "other-addon"
    (other / ".claude-plugin").mkdir(parents=True)
    (other / ".claude-plugin" / "plugin.json").write_text("{}")
    record_addon(home, other, session="old")
    old = addons.sessions_folder() / "old"
    for f in [old, *old.rglob("*")]:
        os.utime(f, (1, 1))
    record_addon(home, ADDON, session="new")
    assert addons.found() == {"example-addon": ADDON}


def test_an_add_on_follows_xdg_state_home(home, session, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "state"))
    record_addon(home, ADDON, session=session, state_home=home / "state")
    assert addons.found() == {"example-addon": ADDON}


def test_an_add_on_whose_folder_is_gone_is_skipped(home, session):
    record_addon(home, home / "removed-by-an-update", session=session)
    assert addons.found() == {}


def test_old_session_folders_are_pruned(home):
    record_addon(home, ADDON, session="old")
    record_addon(home, ADDON, session="recent")
    old = addons.sessions_folder() / "old"
    for f in [old, *old.rglob("*")]:
        os.utime(f, (1, 1))
    addons.prune()
    assert sorted(p.name for p in addons.sessions_folder().iterdir()) == ["recent"]


def test_a_bad_session_id_is_ignored(home, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "../../etc")
    assert addons.current_session() is None


# ---- the command, through bin/worklog ----


@pytest.fixture
def env(home):
    return {"HOME": str(home), "PATH": os.environ["PATH"]}


def test_where_without_a_data_folder(env):
    result = run("where", env=env)
    assert result.returncode == 1
    assert "no data folder" in result.stdout


def test_where_with_worklog_home(env, home):
    result = run("where", env={**env, "WORKLOG_HOME": str(home / "log")})
    assert (result.returncode, result.stdout.strip()) == (0, str(home / "log"))


def test_session_start_hook_prints_nothing_without_a_data_folder(env):
    result = run("hook", "session-start", env=env, stdin='{"source": "startup"}')
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_session_start_hook_prints_the_text(env, home):
    (home / ".local" / "share" / "worklog").mkdir(parents=True)
    result = run("hook", "session-start", env=env, stdin='{"source": "compact"}')
    assert result.returncode == 0
    assert "/.local/share/worklog" in result.stdout


def test_the_command_finds_itself_through_a_symlink(env, tmp_path):
    link = tmp_path / "bin" / "worklog"
    link.parent.mkdir()
    link.symlink_to(WORKLOG)
    result = subprocess.run([str(link), "version"], capture_output=True, text=True, env=env)
    assert result.stdout.strip() == cli.version()


def test_an_unknown_command_shows_the_usage(env):
    result = run("nonsense", env=env)
    assert result.returncode == 2
    assert "worklog where" in result.stderr


def test_python_too_old_is_said_plainly(env, tmp_path):
    """macOS's /usr/bin/python3 is 3.9. A fake python3 fails the version check."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    fake = bin_dir / "python3"
    fake.write_text('#!/bin/sh\ncase "$2" in *print*) echo 3.9.6 ;; *) exit 1 ;; esac\n')
    fake.chmod(0o755)
    for tool in ("dirname", "readlink"):
        (bin_dir / tool).symlink_to(shutil.which(tool))
    result = subprocess.run(
        ["/bin/sh", str(WORKLOG), "version"],
        capture_output=True,
        text=True,
        env={**env, "PATH": str(bin_dir)},
    )
    assert result.returncode == 1
    assert "needs Python 3.11 or later (python3 is 3.9.6)" in result.stderr


def test_worklog_python_is_tried_first(env, tmp_path):
    fake = tmp_path / "chosen-python"
    fake.write_text('#!/bin/sh\necho "chosen $*"\n')
    fake.chmod(0o755)
    result = run("version", env={**env, "WORKLOG_PYTHON": str(fake)})
    assert result.stdout.splitlines()[-1].startswith("chosen -E -s ")


# ---- the hook file ----


def test_the_hook_runs_at_start_and_after_compaction():
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
    (entry,) = hooks["hooks"]["SessionStart"]
    assert set(entry["matcher"].split("|")) >= {"startup", "resume", "clear", "compact"}
    (hook,) = entry["hooks"]
    assert hook["command"].startswith('"${CLAUDE_PLUGIN_ROOT}/bin/worklog" ')
