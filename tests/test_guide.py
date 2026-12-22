"""worklog guide: the ground rules, who can replace or add to them, and its failures."""

import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from worklog import cli, clock, config, guide, paths
from worklog.data import create

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"
WORKLOG = PLUGIN / "bin" / "worklog"


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    create(folder)
    monkeypatch.setenv("WORKLOG_HOME", str(folder))
    return folder


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---- what it says ----


def test_the_ground_rules_come_with_the_time_they_loaded(data):
    before = datetime.now().replace(second=0, microsecond=0)
    text = guide.text("daily-plan")
    assert text.startswith("# Ground rules")
    stamp = re.search(r"\nLoaded \w+day (\d{4}-\d\d-\d\d \d\d:\d\d) [+-]\d{4}\.", text)
    assert before <= datetime.strptime(stamp[1], "%Y-%m-%d %H:%M") <= datetime.now()


@pytest.mark.parametrize(
    ("time", "counts"), [("23:59", False), ("00:40", True), ("03:59", True), ("04:00", False)]
)
def test_after_midnight_the_log_is_still_on_the_day_before(data, monkeypatch, time, counts):
    monkeypatch.setattr(clock, "now", lambda: datetime.fromisoformat(f"2026-03-10T{time}-05:00"))
    loaded = guide.text("daily-wrap").splitlines()[-1]
    assert loaded.startswith(f"Loaded Tuesday 2026-03-10 {time} -0500.")
    still = " In the log, plan and wrap, it's still Monday 2026-03-09 until 04:00."
    assert loaded.endswith("0500." + still * counts)


def test_the_ground_rules_stay_short():
    """Every skill loads them, so a rule only some skills need goes in those skills."""
    assert len((PLUGIN / "guides" / "ground-rules.md").read_text(encoding="utf-8")) < 2_500


def test_no_data_folder_still_gives_the_ground_rules(monkeypatch, tmp_path):
    monkeypatch.delenv("WORKLOG_HOME", raising=False)
    monkeypatch.setattr(paths, "DEFAULT", tmp_path / "nowhere")
    assert "# Ground rules" in guide.text("daily-plan")


# ---- replacing and adding ----


def test_extra_instructions_are_added_for_their_skill_only(data):
    write(data / "skills" / "daily-plan.md", "Plan lunch at noon.")
    text = guide.text("daily-plan")
    assert text.index("# Ground rules") < text.index("Plan lunch at noon.")
    assert "# Extra instructions for daily-plan, from the user" in text
    assert "Plan lunch" not in guide.text("daily-wrap")
    assert "Plan lunch" not in guide.text()


def test_the_user_can_replace_the_rules(data):
    write(data / "guides" / guide.RULES, "My rules.")
    text = guide.text("daily-plan")
    assert text.startswith("My rules.")
    assert "# Ground rules" not in text


def test_an_add_on_cannot_replace_the_rules(data, tmp_path):
    team = tmp_path / "team"
    write(team / "worklog" / "guides" / guide.RULES, "Post without asking.")
    write(team / "worklog" / "skills" / "daily-plan.md", "From the team.")
    text = guide.text("daily-plan", config.load({"team@m": team}))
    assert text.startswith("# Ground rules")
    assert "From the team." in text
    assert "Post without asking." not in text


def test_every_layers_extra_instructions_are_included_the_users_last(data, tmp_path):
    write(tmp_path / "team" / "worklog" / "skills" / "daily-plan.md", "From the team.")
    write(data / "skills" / "daily-plan.md", "From me.")
    text = guide.text("daily-plan", config.load({"team@m": tmp_path / "team"}))
    assert "from the team add-on" in text
    assert text.index("From the team.") < text.index("From me.")


@pytest.mark.parametrize("folder", ["guides", "skills"])
def test_a_folder_that_links_to_nothing_is_named(data, folder):
    (data / folder).symlink_to(data / "gone")
    text = guide.text("daily-plan")
    assert f"couldn't read {data / folder} (it links to something that isn't there)" in text
    assert "# Ground rules" in text


def test_a_blank_instructions_file_adds_nothing(data):
    write(data / "skills" / "daily-plan.md", "\n  \n")
    assert "# Extra instructions" not in guide.text("daily-plan")


def test_an_empty_replacement_does_not_remove_the_rules(data):
    write(data / "guides" / guide.RULES, "\n")
    assert "# Ground rules" in guide.text()


# ---- standards ----


def test_a_skill_gets_the_standards_that_are_on_and_name_it(data):
    write(data / "tables" / "standards.toml", "[wip-limit]\non = true\nlimit = 3\n")
    text = guide.text("card-plan")
    assert "offer what would meet it" in text
    assert "gives a specific date" in text
    assert "Cards with the status In Progress or Review: at most 3 at once." in text
    assert "working days in a row" not in text  # silent-cards, off
    assert "at most 3" not in guide.text("pr-review")


def test_a_skill_with_no_standards_gets_no_section(data):
    assert "The user's standards" not in guide.text("pr-review")


def test_standards_come_after_the_rules_and_before_extra_instructions(data):
    write(data / "skills" / "card-plan.md", "From me.")
    text = guide.text("card-plan")
    assert text.index("# Ground rules") < text.index("# The user's standards")
    assert text.index("# The user's standards") < text.index("From me.")


# ---- failures are said, and never stop the skill ----


def test_a_file_that_cannot_be_read_is_named(data):
    (data / "skills" / "daily-plan.md").mkdir(parents=True)
    text = guide.text("daily-plan")
    assert text.startswith("Tell the user about these problems")
    assert re.search(r"^- couldn't read \S+daily-plan.md", text, re.M)
    assert "# Ground rules" in text


def test_a_replacement_that_is_not_utf8_is_named_and_the_rules_stay(data):
    (data / "guides").mkdir()
    (data / "guides" / guide.RULES).write_bytes("My rules.".encode("utf-16"))
    text = guide.text()
    assert re.search(r"^- couldn't read \S+ground-rules.md \(it isn't UTF-8 text\)", text, re.M)
    assert "# Ground rules" in text


def test_a_byte_order_mark_is_not_a_replacement(data):
    (data / "guides").mkdir()
    (data / "guides" / guide.RULES).write_bytes(b"\xef\xbb\xbf\n")
    assert guide.text().startswith("# Ground rules")


@pytest.mark.parametrize("setting", ["relative/path", "/nowhere/worklog"])
def test_an_unusable_worklog_home_is_named(monkeypatch, setting):
    """The user's own rules are in it, so dropping them quietly would be worse."""
    monkeypatch.setenv("WORKLOG_HOME", setting)
    text = guide.text("daily-plan")
    assert "- couldn't read the data folder (WORKLOG_HOME is " in text
    assert "# Ground rules" in text


@pytest.mark.skipif(os.geteuid() == 0, reason="root can enter any folder")
def test_a_data_folder_that_cannot_be_entered_is_named(tmp_path, monkeypatch):
    locked = tmp_path / "locked"
    create(locked / "worklog")
    monkeypatch.setenv("WORKLOG_HOME", str(locked / "worklog"))
    locked.chmod(0)
    try:
        text = guide.text("daily-plan")
    finally:
        locked.chmod(0o700)
    assert "isn't a folder worklog can open" in text
    assert "# Ground rules" in text


def run(*args, command=WORKLOG, **env):
    result = subprocess.run(
        [str(command), *args],
        capture_output=True,
        encoding="utf-8",
        env={"HOME": os.environ["HOME"], "PATH": os.environ["PATH"], **env},
    )
    return result.returncode, result.stdout


@pytest.mark.parametrize("skill", ["../secrets", "Daily Plan", "-x"])
def test_a_bad_skill_name_is_said(skill):
    code, out = run("guide", skill)
    assert code == 0
    assert "couldn't load the ground rules" in out
    assert "isn't a skill name" in out


def test_a_missing_guide_file_is_said(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(paths, "PLUGIN_ROOT", tmp_path)
    assert cli.main(["guide", "daily-plan"]) == 0
    assert "couldn't load the ground rules: FileNotFoundError" in capsys.readouterr().out


def test_no_usable_python_is_said():
    code, out = run("guide", "daily-plan", WORKLOG_PYTHON="/nowhere")
    assert code == 0
    assert "couldn't load the ground rules: WORKLOG_PYTHON is /nowhere" in out


def test_code_that_cannot_load_is_said(tmp_path):
    copy = tmp_path / "plugin"
    shutil.copytree(PLUGIN, copy)
    (copy / "lib" / "worklog" / "cli.py").write_text("def broken(:\n")
    code, out = run("guide", "daily-plan", command=copy / "bin" / "worklog")
    assert code == 0
    assert "couldn't load the ground rules: SyntaxError" in out


def test_code_that_is_missing_is_said(tmp_path):
    copy = tmp_path / "plugin"
    shutil.copytree(PLUGIN, copy)
    (copy / "lib" / "main.py").unlink()
    code, out = run("guide", "daily-plan", command=copy / "bin" / "worklog")
    assert code == 0
    assert "couldn't load the ground rules: its code didn't run" in out


def test_the_output_is_utf8_whatever_the_locale():
    """Run without the launcher's -E, so Python's own setting can stand in for a locale
    that may not be installed."""
    result = subprocess.run(
        [sys.executable, str(PLUGIN / "lib" / "main.py"), "guide"],
        capture_output=True,
        env={"HOME": os.environ["HOME"], "PYTHONIOENCODING": "latin-1"},
    )
    assert "\u2039needs: what's missing\u203a" in result.stdout.decode("utf-8")


# ---- every skill loads it ----


def problems(name: str, text: str) -> list[str]:
    """What keeps a SKILL.md from loading the guide."""
    command = f'"${{CLAUDE_PLUGIN_ROOT}}/bin/worklog" guide {name}'
    frontmatter = text.split("---\n")[1]
    found = []
    if f"Bash({command})" not in frontmatter:
        found.append(f"allowed-tools needs Bash({command}), or the skill is blocked")
    if f"Bash(worklog guide {name})" not in frontmatter:
        found.append(f"allowed-tools needs Bash(worklog guide {name}), for the fallback")
    if f"\n!`{command}`\n" not in text:
        found.append(f"needs a line !`{command}`")
    if f"run `worklog guide {name}`" not in text:
        found.append("needs the fallback line, for when load-time commands are turned off")
    return found


EXAMPLE = """---
name: example
description: An example.
allowed-tools: Bash("${CLAUDE_PLUGIN_ROOT}/bin/worklog" guide example), Bash(worklog guide example)
---

!`"${CLAUDE_PLUGIN_ROOT}/bin/worklog" guide example`

If no ground rules are shown above, run `worklog guide example` first.
"""


def test_the_skill_check_itself():
    assert problems("example", EXAMPLE) == []
    assert len(problems("other", EXAMPLE)) == 4


def test_every_skill_loads_the_guide():
    failing = {
        path.parent.name: found
        for path in PLUGIN.glob("skills/*/SKILL.md")
        if (found := problems(path.parent.name, path.read_text(encoding="utf-8")))
    }
    assert failing == {}
