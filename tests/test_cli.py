"""The worklog command: the data folder, the session-start text, add-ons and the launcher."""

import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from worklog import addons, cli, paths
from worklog.data import create

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugin"
WORKLOG = PLUGIN / "bin" / "worklog"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty home, with none of the variables worklog reads."""
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in (
        "WORKLOG_HOME",
        "WORKLOG_PYTHON",
        "CLAUDE_PROJECT_DIR",
        "CLAUDE_PLUGIN_DATA",
        "CLAUDE_ENV_FILE",
        "WORKLOG_ADDONS",
    ):
        monkeypatch.delenv(name, raising=False)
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
    create(paths.DEFAULT)
    assert paths.data_folder() == paths.DEFAULT


def test_worklog_home_wins(home, monkeypatch):
    create(paths.DEFAULT)
    create(home / "elsewhere")
    monkeypatch.setenv("WORKLOG_HOME", str(home / "elsewhere"))
    assert paths.data_folder() == home / "elsewhere"


@pytest.mark.parametrize(
    ("setting", "problem"),
    [
        ("log", "isn't a full path"),
        ("~no-such-user/worklog", "isn't a full path"),
        ("/nowhere/worklog", "isn't a folder"),
    ],
)
def test_an_unusable_worklog_home_means_none_not_the_default(home, monkeypatch, setting, problem):
    """A relative path would be a different folder in every project; a missing one is a
    typo or a moved folder. Neither falls back to the default."""
    create(paths.DEFAULT)
    monkeypatch.setenv("WORKLOG_HOME", setting)
    assert paths.data_folder() is None
    assert problem in paths.data_folder_problem()


# ---- the session-start text ----


def test_no_text_without_a_data_folder(home):
    assert cli.session_text() == ""


def test_a_folder_that_is_not_set_up_is_left_alone_and_said(home):
    """It could be any folder, pointed at by mistake."""
    paths.DEFAULT.mkdir(parents=True)
    assert paths.data_folder() is None
    assert "isn't keeping a log" in cli.session_text()
    assert "has no format.json" in cli.session_text()
    assert list(paths.DEFAULT.iterdir()) == []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("on = maybe", "nothing is being recorded"),
        ("on = false\nignored = []", "with recording turned off"),
    ],
)
def test_a_log_that_is_not_being_kept_is_said(home, text, said):
    create(paths.DEFAULT)
    (paths.DEFAULT / "recording.toml").write_text(text)
    assert said in cli.session_text()
    assert "is keeping a work log" not in cli.session_text()


@pytest.mark.parametrize(
    ("file", "text", "said"),
    [
        ("format.json", "{", "couldn't read"),
        ("format.json", '{"plans": 2}', "a newer worklog has updated the plans"),
        (
            "recording.toml",
            'on = true\nignored = ["/nowhere/*"]',
            "the ignored folder /nowhere/* doesn't exist",
        ),
        (
            "recording.toml",
            'on = true\nignored = []\nignore = ["~/personal"]',
            "recording.toml has 'ignore', which this version doesn't know",
        ),
    ],
)
def test_a_problem_with_the_folder_is_said_while_the_log_is_kept(home, file, text, said):
    create(paths.DEFAULT)
    (paths.DEFAULT / file).write_text(text)
    assert "is keeping a work log" in cli.session_text()
    assert "Tell the user: " in cli.session_text()
    assert cli.session_text().count(said) == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root can open anything")
def test_a_folder_that_cannot_be_opened_is_said(home):
    create(paths.DEFAULT)
    paths.DEFAULT.chmod(0)
    try:
        assert "isn't allowed to open" in cli.session_text()
    finally:
        paths.DEFAULT.chmod(0o700)


def test_text_over_its_budget_is_cut_to_fit(home, monkeypatch):
    create(paths.DEFAULT)
    monkeypatch.setattr(cli, "SESSION_TEXT_BUDGET", 20)
    assert len(cli.session_text()) == 20


# ---- a hook never fails loudly ----


def test_a_failing_hook_exits_0_and_logs_for_doctor(home, monkeypatch, capsys):
    def broken():
        raise RuntimeError("boom")

    monkeypatch.setitem(cli.HOOKS, "session-start", broken)
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(home / "plugin-data"))
    assert cli.main(["hook", "session-start"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "RuntimeError: boom" in captured.err
    log = (home / "plugin-data" / cli.HOOK_ERRORS).read_text()
    assert " session-start " in log
    assert "RuntimeError: boom" in log


def test_an_unknown_hook_exits_0_and_logs(env, tmp_path):
    """Exit 2 from a hook is a blocking error in Claude Code."""
    data = tmp_path / "plugin-data"
    result = run("hook", "no-such-hook", env={**env, "CLAUDE_PLUGIN_DATA": str(data)})
    assert (result.returncode, result.stdout) == (0, "")
    assert "no hook named 'no-such-hook'" in (data / cli.HOOK_ERRORS).read_text()


def test_a_hook_whose_code_is_missing_still_exits_0_and_logs(env, tmp_path):
    copy = tmp_path / "plugin"
    shutil.copytree(PLUGIN, copy)
    (copy / "lib" / "main.py").unlink()
    result = subprocess.run(
        [str(copy / "bin" / "worklog"), "hook", "session-start"],
        input="{}",
        capture_output=True,
        text=True,
        env={**env, "CLAUDE_PLUGIN_DATA": str(tmp_path / "state")},
    )
    assert (result.returncode, result.stdout) == (0, "")
    assert "its code didn't run" in (tmp_path / "state" / "hook-errors.log").read_text()


def test_the_hook_error_log_starts_over_when_large(home, monkeypatch):
    monkeypatch.setitem(cli.HOOKS, "session-start", lambda: 1 / 0)
    data = home / "plugin-data"
    data.mkdir()
    (data / cli.HOOK_ERRORS).write_text("x" * (cli.HOOK_ERRORS_MAX + 1))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(data))
    cli.main(["hook", "session-start"])
    log = (data / cli.HOOK_ERRORS).read_text()
    assert log.count("ZeroDivisionError") == 1
    assert len(log) < cli.HOOK_ERRORS_MAX


def test_a_plugin_that_cannot_load_still_exits_0_from_a_hook(env, tmp_path):
    copy = tmp_path / "plugin"
    shutil.copytree(PLUGIN, copy)
    (copy / "lib" / "worklog" / "cli.py").write_text("def broken(:\n")
    hook = subprocess.run(
        [str(copy / "bin" / "worklog"), "hook", "session-start"],
        capture_output=True,
        text=True,
        env={**env, "CLAUDE_PLUGIN_DATA": str(tmp_path / "plugin-data")},
    )
    assert (hook.returncode, hook.stdout) == (0, "")
    assert "couldn't load" in hook.stderr
    log = (tmp_path / "plugin-data" / cli.HOOK_ERRORS).read_text()
    assert " session-start loader" in log
    assert "SyntaxError" in log
    command = subprocess.run(
        [str(copy / "bin" / "worklog"), "version"], capture_output=True, text=True, env=env
    )
    assert command.returncode == 1
    assert "SyntaxError" in command.stderr


def test_text_names_the_data_folder_and_version(home):
    create(paths.DEFAULT)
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
    found = addons.found(["team-rules@team-market", "turned-off@team-market", "not@installed"])
    assert found == {"team-rules@team-market": Path("/cache/team-rules/1.2.0")}


def test_claude_is_asked_in_the_project_folder(fake_claude, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    addons.found(["team-rules@team-market"], cwd=project)
    assert (tmp_path / "claude-ran-in").read_text().strip() == str(project)


def test_claude_is_not_asked_when_no_add_ons_are_listed(fake_claude, tmp_path):
    assert addons.found([]) == {}
    assert not (tmp_path / "claude-ran-in").exists()


def test_claude_is_asked_in_claude_project_dir_when_set(fake_claude, tmp_path, monkeypatch):
    """The list applies a project's plugin settings only from the project's top folder."""
    project = tmp_path / "project"
    (project / "sub").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.chdir(project / "sub")
    addons.found(["team-rules@team-market"])
    assert (tmp_path / "claude-ran-in").read_text().strip() == str(project)


@pytest.mark.parametrize(
    ("output", "error"),
    [
        ("not json", "no JSON"),
        ('{"plugins": []}', "unexpected shape"),
        ("null", "unexpected shape"),
        ('["a string"]', "unexpected shape"),
    ],
)
def test_bad_output_is_an_error_not_an_empty_list(fake_claude, tmp_path, output, error):
    (tmp_path / "plugins.json").write_text(output)
    with pytest.raises(addons.AddonError, match=error):
        addons.found(["team-rules@team-market"])


@pytest.mark.parametrize(
    "entry",
    [
        {"enabled": True, "installPath": "/x"},  # no id
        {"id": "team-rules@m", "isEnabled": True, "installPath": "/x"},  # enabled renamed
        {"id": "team-rules@m", "enabled": True},  # no folder
        {"id": "team-rules@m", "enabled": True, "installPath": {"a": 1}},  # not a path
    ],
)
def test_an_entry_missing_a_field_is_an_error_not_an_add_on_turned_off(
    fake_claude, tmp_path, entry
):
    (tmp_path / "plugins.json").write_text(json.dumps([entry]))
    with pytest.raises(addons.AddonError):
        addons.found(["team-rules@team-market"])


def test_built_in_plugins_have_no_folder_and_are_skipped(fake_claude, tmp_path):
    entries = [*PLUGINS, {"id": "agents-md@builtin", "enabled": True}]
    (tmp_path / "plugins.json").write_text(json.dumps(entries))
    assert addons.found(["team-rules@team-market"]) == {
        "team-rules@team-market": Path("/cache/team-rules/1.2.0")
    }


def test_output_that_is_not_utf8_is_still_read(fake_claude, tmp_path):
    listing = json.dumps(PLUGINS).encode().replace(b"team-market", b"team-m\xffrket")
    (tmp_path / "plugins.json").write_bytes(listing)
    assert "team-rules@team-m\ufffdrket" in addons.found(["team-rules@team-m\ufffdrket"])


def test_claude_failing_is_an_error(fake_claude, tmp_path):
    (tmp_path / "claude-bin" / "claude").write_text("#!/bin/sh\necho 'not logged in' >&2\nexit 3\n")
    with pytest.raises(addons.AddonError, match="failed: not logged in"):
        addons.found(["team-rules@team-market"])


def test_claude_hanging_is_an_error(fake_claude, tmp_path, monkeypatch):
    (tmp_path / "claude-bin" / "claude").write_text("#!/bin/sh\nexec sleep 5\n")
    monkeypatch.setattr(addons, "TIMEOUT", 0.5)
    with pytest.raises(addons.AddonError, match="took over"):
        addons.found(["team-rules@team-market"])


def test_the_timeout_is_well_under_the_hooks():
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
    hook_timeout = hooks["hooks"]["SessionStart"][0]["hooks"][0]["timeout"]
    assert hook_timeout / 2 >= addons.TIMEOUT


def test_no_claude_command_is_an_error(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(addons.AddonError, match="isn't on PATH"):
        addons.found(["team-rules@team-market"])


def test_two_marketplaces_can_have_the_same_plugin_name(fake_claude, tmp_path):
    other = {"id": "team-rules@other", "enabled": True, "installPath": "/cache/other"}
    (tmp_path / "plugins.json").write_text(json.dumps([*PLUGINS, other]))
    assert addons.found(["team-rules@other"]) == {"team-rules@other": Path("/cache/other")}


@pytest.fixture
def listed(fake_claude, home):
    """Settings that list an add-on that's on, in a real folder, and one that's off."""
    team = fake_claude / "it's a team"  # a quote and spaces, for the shell
    team.mkdir()
    (fake_claude / "plugins.json").write_text(
        json.dumps([{**PLUGINS[0], "installPath": str(team)}, *PLUGINS[1:]])
    )
    create(paths.DEFAULT)
    names = ["team-rules@team-market", "turned-off@team-market"]
    (paths.DEFAULT / "settings.toml").write_text(f"addons = {json.dumps(names)}\n")
    return team


def test_the_addons_command(listed, env):
    result = run("addons", env={**env, "PATH": os.environ["PATH"]})
    assert result.stdout.splitlines() == [
        f"team-rules@team-market\t{listed}",
        "turned-off@team-market\toff here, or not installed",
    ]


def test_the_addons_command_says_when_it_could_not_check(listed, fake_claude, env):
    (fake_claude / "plugins.json").write_text("not json")
    result = run("addons", env={**env, "PATH": os.environ["PATH"]})
    assert result.returncode == 2
    assert "couldn't check add-ons" in result.stderr
    assert result.stdout.splitlines()[0] == "team-rules@team-market\tcouldn't check"


def test_the_addons_command_fails_only_for_the_list(listed, env):
    with (paths.DEFAULT / "settings.toml").open("a") as out:
        out.write("typo = 1\n")
    result = run("addons", env=env)
    assert result.returncode == 0
    assert "no setting called typo" in result.stderr


def test_the_addons_command_fails_without_a_usable_data_folder(env):
    result = run("addons", env={**env, "WORKLOG_HOME": "/nowhere"})
    assert (result.returncode, result.stdout) == (2, "")


def test_one_badly_written_name_does_not_cost_the_others(listed, env):
    (paths.DEFAULT / "settings.toml").write_text(
        'addons = ["oops", "a@b@c", "team-rules@team-market", "gone@m"]\n'
    )
    result = run("addons", env=env)
    assert result.returncode == 2
    assert result.stdout.splitlines() == [
        f"team-rules@team-market\t{listed}",
        "gone@m\toff here, or not installed",
    ]
    assert "'a@b@c' has to be written" in result.stderr
    assert "'oops' has to be written plugin@marketplace" in result.stderr


@pytest.mark.parametrize("text", ['addons = "team-rules@team-market"', "addons = ["])
def test_a_list_that_cannot_be_read_never_looks_like_no_add_ons(listed, env, text):
    (paths.DEFAULT / "settings.toml").write_text(text)
    result = run("addons", env=env)
    assert (result.returncode, result.stdout) == (2, "")
    assert "settings.toml" in result.stderr


def test_session_start_keeps_other_hooks_variables_and_asks_again(listed, monkeypatch):
    """The file is shared by every hook, and a resumed session can carry an old answer."""
    env_file = listed.parent / "env"
    env_file.write_text("export OTHER=1\n")
    monkeypatch.setenv("CLAUDE_ENV_FILE", str(env_file))
    names = ["team-rules@team-market"]
    old = {"names": names, "found": {names[0]: str(listed.parent)}}
    monkeypatch.setenv(addons.PASSED, json.dumps(old))
    addons.pass_to_session(names)
    lines = env_file.read_text().splitlines()
    assert lines[0] == "export OTHER=1"
    assert "a team" in lines[1]


def test_session_start_does_not_read_add_ons_from_newer_settings(listed, monkeypatch, home):
    env_file = home / "env"
    monkeypatch.setenv("CLAUDE_ENV_FILE", str(env_file))
    (paths.DEFAULT / "format.json").write_text('{"settings": 2}')
    monkeypatch.setattr("sys.stdin", io.StringIO("{}"))
    cli.hook_session_start()
    assert not env_file.exists()


def test_session_start_passes_the_add_ons_to_the_sessions_commands(listed, fake_claude, env):
    env_file = fake_claude / "env file"
    env = {**env, "PATH": os.environ["PATH"], "CLAUDE_ENV_FILE": str(env_file)}
    assert "keeping a work log" in run("hook", "session-start", env=env, stdin="{}").stdout
    (fake_claude / "claude-ran-in").unlink()
    result = subprocess.run(
        ["sh", "-c", f'. "{env_file}"; "{WORKLOG}" addons'],
        capture_output=True,
        text=True,
        env=env,
    )
    assert f"team-rules@team-market\t{listed}\n" in result.stdout
    assert not (fake_claude / "claude-ran-in").exists(), "claude was asked again"


@pytest.mark.parametrize(
    "passed",
    [
        "",
        "not json",
        "[]",
        '{"names": ["team-rules@team-market"], "found": {"team-rules@team-market": "/gone"}}',
        '{"names": ["other@m"], "found": {}}',  # settings changed since
        '{"names": ["team-rules@team-market"], "found": {"team-rules@team-market": 3}}',
    ],
)
def test_an_answer_that_no_longer_holds_is_asked_for_again(listed, monkeypatch, passed):
    monkeypatch.setenv(addons.PASSED, passed)
    names = ["team-rules@team-market"]
    assert addons.for_session(names) == {"team-rules@team-market": listed}


def test_a_failed_lookup_at_session_start_is_logged_and_keeps_the_text(listed, fake_claude, env):
    (fake_claude / "plugins.json").write_text("not json")
    env_file = fake_claude / "env"
    data = fake_claude / "plugin-data"
    env = {**env, "PATH": os.environ["PATH"], "CLAUDE_ENV_FILE": str(env_file)}
    result = run("hook", "session-start", env={**env, "CLAUDE_PLUGIN_DATA": str(data)})
    assert result.returncode == 0
    assert "keeping a work log" in result.stdout
    assert not env_file.exists()
    assert "gave no JSON" in (data / cli.HOOK_ERRORS).read_text()


# ---- the command, through bin/worklog ----


@pytest.fixture
def env(home):
    return {"HOME": str(home), "PATH": os.environ["PATH"]}


def test_where_without_a_data_folder(env):
    result = run("where", env=env)
    assert (result.returncode, result.stdout) == (1, "")
    assert "no data folder: WORKLOG_HOME isn't set" in result.stderr


def test_where_names_what_is_wrong_with_worklog_home(env):
    result = run("where", env={**env, "WORKLOG_HOME": "log"})
    assert (result.returncode, result.stdout) == (1, "")
    assert "isn't a full path" in result.stderr


def test_where_with_worklog_home(env, home):
    create(home / "log")
    result = run("where", env={**env, "WORKLOG_HOME": str(home / "log")})
    assert (result.returncode, result.stdout.strip()) == (0, str(home / "log"))


def test_session_start_hook_prints_nothing_without_a_data_folder(env):
    result = run("hook", "session-start", env=env, stdin='{"source": "startup"}')
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_session_start_hook_prints_the_text(env, home):
    create(home / ".local" / "share" / "worklog")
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


def fake_bin(tmp_path):
    """A PATH holding only the tools bin/worklog needs, and no Python."""
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    for tool in ("dirname", "readlink", "uname", "date", "mkdir"):
        (bin_dir / tool).symlink_to(shutil.which(tool))
    return bin_dir


def old_python3(bin_dir):
    """macOS's /usr/bin/python3 is 3.9: this one fails the version check."""
    fake = bin_dir / "python3"
    fake.write_text('#!/bin/sh\ncase "$2" in *print*) echo 3.9.6 ;; *) exit 1 ;; esac\n')
    fake.chmod(0o755)


def run_with_path(bin_dir, *args, env):
    return subprocess.run(
        ["/bin/sh", str(WORKLOG), *args],
        capture_output=True,
        text=True,
        env={**env, "PATH": str(bin_dir)},
    )


def test_python_too_old_is_said_plainly(env, tmp_path):
    bin_dir = fake_bin(tmp_path)
    old_python3(bin_dir)
    result = run_with_path(bin_dir, "version", env=env)
    assert result.returncode == 1
    assert "needs Python 3.11 or later (python3 is 3.9.6)" in result.stderr


def test_python_too_old_in_a_hook_exits_0_and_logs(env, tmp_path):
    bin_dir = fake_bin(tmp_path)
    old_python3(bin_dir)
    data = tmp_path / "plugin-data"
    result = run_with_path(
        bin_dir, "hook", "session-start", env={**env, "CLAUDE_PLUGIN_DATA": str(data)}
    )
    assert (result.returncode, result.stdout) == (0, "")
    log = (data / cli.HOOK_ERRORS).read_text()
    assert " session-start launcher" in log
    assert "needs Python 3.11 or later" in log


def test_a_bad_worklog_python_in_a_hook_exits_0_and_logs(env, tmp_path):
    data = tmp_path / "plugin-data"
    hook_env = {**env, "WORKLOG_PYTHON": "/nowhere", "CLAUDE_PLUGIN_DATA": str(data)}
    result = run("hook", "session-start", env=hook_env)
    assert (result.returncode, result.stdout) == (0, "")
    assert "WORKLOG_PYTHON is /nowhere" in (data / cli.HOOK_ERRORS).read_text()


def test_worklog_python_is_used_and_its_check_prints_nothing(env, tmp_path):
    fake = tmp_path / "chosen-python"
    fake.write_text('#!/bin/sh\necho "chosen $*"\n')
    fake.chmod(0o755)
    result = run("version", env={**env, "WORKLOG_PYTHON": str(fake)})
    assert result.stdout == f"chosen -E -s {PLUGIN / 'lib' / 'main.py'} version\n"


def test_a_broken_worklog_python_is_said_plainly(env, tmp_path):
    result = run("version", env={**env, "WORKLOG_PYTHON": str(tmp_path / "nowhere")})
    assert result.returncode == 1
    assert "WORKLOG_PYTHON is" in result.stderr


def test_versioned_pythons_are_tried_before_python3(env, tmp_path):
    """On a Mac without the developer tools, running python3 opens an install dialog."""
    bin_dir = fake_bin(tmp_path)
    marker = tmp_path / "python3-ran"
    fake = bin_dir / "python3"
    fake.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
    fake.chmod(0o755)
    (bin_dir / "python3.11").symlink_to(sys.executable)
    result = run_with_path(bin_dir, "version", env=env)
    assert result.stdout.strip() == cli.version()
    assert not marker.exists()


# ---- the hook file ----


def test_the_hook_runs_on_every_kind_of_session_start():
    """No matcher: startup, resume, clear, compact, fork, and any kind added later."""
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())
    (entry,) = hooks["hooks"]["SessionStart"]
    assert "matcher" not in entry
    (hook,) = entry["hooks"]
    assert hook["command"].startswith('"${CLAUDE_PLUGIN_ROOT}/bin/worklog" ')
