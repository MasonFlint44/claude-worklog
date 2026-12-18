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


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty home, with no WORKLOG_HOME."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("WORKLOG_HOME", raising=False)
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


# ---- add-ons, from claude plugin list ----

PLUGINS = [
    {"id": "team-rules@team-market", "enabled": True, "installPath": "/cache/team-rules/1.2.0"},
    {"id": "turned-off@team-market", "enabled": False, "installPath": "/cache/turned-off/0.1.0"},
    {"id": "worklog@toolbox", "enabled": True, "installPath": "/cache/worklog/0.0.2"},
]


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """A claude command that prints a plugin list, and records where it was run."""
    bin_dir = tmp_path / "claude-bin"
    bin_dir.mkdir()
    listing = tmp_path / "plugins.json"
    listing.write_text(json.dumps(PLUGINS))
    script = bin_dir / "claude"
    script.write_text(
        "#!/bin/sh\n"
        f'pwd > "{tmp_path}/claude-ran-in"\n'
        '[ "$*" = "plugin list --json" ] || exit 9\n'
        f'cat "{listing}"\n'
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return tmp_path


def test_enabled_add_ons_are_found_with_their_folders(fake_claude):
    found = addons.found(["team-rules", "turned-off", "not-installed"])
    assert found == {"team-rules": Path("/cache/team-rules/1.2.0")}


def test_claude_is_asked_in_the_project_folder(fake_claude, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    addons.found(["team-rules"], cwd=project)
    assert (tmp_path / "claude-ran-in").read_text().strip() == str(project)


def test_claude_is_not_asked_when_no_add_ons_are_listed(fake_claude, tmp_path):
    assert addons.found([]) == {}
    assert not (tmp_path / "claude-ran-in").exists()


def test_a_failing_claude_is_an_error_not_an_empty_list(fake_claude, tmp_path):
    (tmp_path / "plugins.json").write_text("not json")
    with pytest.raises(addons.AddonError, match="no JSON"):
        addons.found(["team-rules"])


def test_no_claude_command_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(addons.AddonError, match="isn't on PATH"):
        addons.found(["team-rules"])


def test_the_addons_command(fake_claude, env):
    result = run("addons", "team-rules", "turned-off", env={**env, "PATH": os.environ["PATH"]})
    assert (result.returncode, result.stdout) == (0, "team-rules\t/cache/team-rules/1.2.0\n")


def test_the_addons_command_says_when_it_could_not_check(fake_claude, env):
    (fake_claude / "plugins.json").write_text("not json")
    result = run("addons", "team-rules", env={**env, "PATH": os.environ["PATH"]})
    assert result.returncode == 2
    assert "couldn't check add-ons" in result.stderr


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
