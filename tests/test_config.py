"""Settings and tables: the defaults, the layers, and mistakes that are said and skipped."""

import re
import tomllib
from pathlib import Path

import pytest

from worklog import addons, cli, config, paths

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "plugin" / "config"


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv("WORKLOG_HOME", str(folder))
    return folder


@pytest.fixture
def team(tmp_path):
    (tmp_path / "team" / "worklog").mkdir(parents=True)
    return tmp_path / "team"


@pytest.fixture
def limit_setting(tmp_path, monkeypatch):
    """A copy of the defaults with a number to set, since the real ones have none yet."""
    copy = tmp_path / "plugin" / "config"
    (copy / "tables").mkdir(parents=True)
    for path in CONFIG.rglob("*.toml"):
        (copy / path.relative_to(CONFIG)).write_text(path.read_text())
    with (copy / "settings.toml").open("a") as out:
        out.write('\n[idle_min]\ntype = "int"\ndefault = 30\ndescription = "Idle minutes."\n')
    monkeypatch.setattr(paths, "PLUGIN_ROOT", tmp_path / "plugin")


def write(folder, name, text):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---- the defaults ----


def test_the_defaults_load_with_no_problems(data):
    loaded = config.load()
    assert loaded.problems == []
    for setting in loaded.settings.values():
        assert config.fits(setting.value, config.TYPES[setting.type])
        assert setting.description


def test_every_default_row_is_kept():
    """A row dropped for a mistake would show up as a problem; this is the other half."""
    loaded = config.load({})
    for table in config.REQUIRED:
        written = tomllib.loads((CONFIG / "tables" / f"{table}.toml").read_text())
        assert list(loaded.tables[table]) == list(written)


def test_only_the_date_standard_starts_on():
    assert list(config.load({}).rows("standards")) == ["date-in-answers"]


def test_standards_name_skills_that_are_planned():
    design = (ROOT / "docs" / "design.md").read_text()
    planned = set(re.findall(r"`([a-z-]+)`", design.split("## Skills")[1].split("## Req")[0]))
    for row_id, row in config.load({}).tables["standards"].items():
        assert set(row.get("skills", [])) <= planned, row_id


# ---- layers ----


def test_an_add_on_changes_a_setting_and_the_user_wins(data, team, limit_setting):
    assert config.load({}).settings["idle_min"].value == 30
    write(team, "worklog/settings.toml", "idle_min = 20\n")
    setting = config.load({"team@m": team}).settings["idle_min"]
    assert (setting.value, setting.owner) == (20, "the team add-on")
    write(data, "settings.toml", "idle_min = 10  # I step away a lot\n")
    setting = config.load({"team@m": team}).settings["idle_min"]
    assert (setting.value, setting.owner) == (10, "the user")


def test_a_row_is_changed_field_by_field(data, team):
    write(team, "worklog/tables/standards.toml", "[wip-limit]\non = true\nlimit = 3\n")
    write(data, "tables/standards.toml", "[wip-limit]\nlimit = 1\n")
    loaded = config.load({"team@m": team})
    assert "At most 1 cards" in " ".join(loaded.standards("card-plan"))
    assert loaded.owners["standards", "wip-limit"] == "the user"


def test_a_row_can_be_added_turned_off_and_moved(data):
    write(
        data,
        "tables/categories.toml",
        '[learning]\non = false\n\n[on-call]\ntext = "On-call duty."\nbefore = "support"\n',
    )
    loaded = config.load()
    rows = list(loaded.rows("categories"))
    assert "learning" not in rows
    assert rows.index("on-call") == rows.index("support") - 1
    assert loaded.problems == []


def test_a_row_can_go_before_one_added_after_it(data):
    write(data, "tables/tags.toml", '[a]\ntext = "A"\nbefore = "b"\n\n[b]\ntext = "B"\n')
    assert list(config.load().tables["tags"])[-2:] == ["a", "b"]


def test_a_standard_with_no_skills_goes_to_every_skill(data):
    write(data, "tables/standards.toml", '[mine]\ntext = "At least {tests} tests."\ntests = 4\n')
    assert "At least 4 tests." in config.load().standards("pr-review")


# ---- mistakes ----


@pytest.mark.parametrize(
    ("name", "text", "problem"),
    [
        ("settings.toml", "idle_mins = 5", "there's no setting called idle_mins"),
        ("settings.toml", 'idle_min = "5"', "idle_min has to be a whole number"),
        ("settings.toml", "idle_min = true", "idle_min has to be a whole number"),
        ("settings.toml", "addons = [1]", "addons has to be a list of text"),
        ("settings.toml", "[standards.wip-limit]\non = true", "go in tables/standards.toml"),
        ("settings.toml", "idle_min = ", "couldn't read"),
        ("tables/standard.toml", "", "there's no table called standard"),
        ("tables/standards.toml", "[wip-limit]\nlimt = 3", "sets limt, which its text"),
        ("tables/standards.toml", "[wip-limit]\nonn = true", "no field called onn"),
        ("tables/standards.toml", '[wip-limit]\non = "yes"', "on has to be true or false"),
        ("tables/standards.toml", "[wip-limits]\non = true", "a new row needs text"),
        ("tables/standards.toml", "on = true", "on isn't a row"),
        ("tables/tags.toml", '["My Tag"]\ntext = "x"', "My Tag isn't a row"),
        ("tables/tags.toml", '[focus]\nbefore = "nope"', "can't go before nope"),
        ("tables/tags.toml", '[focus]\nbefore = "focus"', "can't go before focus"),
        ("tables", "not a folder", "couldn't read"),
    ],
)
def test_a_mistake_is_said_and_the_defaults_stay(data, limit_setting, name, text, problem):
    before = config.load({})
    write(data, name, text)
    loaded = config.load({})
    assert len(loaded.problems) == 1
    assert problem in loaded.problems[0]
    assert loaded.settings == before.settings
    for table in config.REQUIRED:
        assert loaded.standards() == before.standards()
        assert set(before.tables[table]) <= set(loaded.tables[table])


def test_a_new_standard_missing_its_number_is_said(data):
    write(data, "tables/standards.toml", '[x]\ntext = "{n} a day"\n')
    loaded = config.load()
    assert loaded.problems == ["standards: x needs a number called n"]
    assert "{n} a day" in loaded.standards()


def test_the_rest_of_a_row_with_a_mistake_still_counts(data):
    write(data, "tables/standards.toml", "[wip-limit]\non = true\nlimit = '3'\n")
    loaded = config.load()
    assert len(loaded.problems) == 1
    assert "At most 2 cards" in " ".join(loaded.standards())


def test_an_add_on_cannot_bring_in_add_ons(team):
    write(team, "worklog/settings.toml", 'addons = ["other@m"]\n')
    loaded = config.load({"team@m": team})
    assert loaded.settings["addons"].value == []
    assert "only the user can set addons" in loaded.problems[0]


# ---- add-ons that aren't there ----


def test_a_change_to_the_row_of_an_add_on_that_is_off_is_no_mistake(data, monkeypatch):
    """The add-on can be off in this project only; the change waits for it."""
    write(data, "settings.toml", 'addons = ["team@m"]\n')
    write(data, "tables/standards.toml", "[team-rule]\non = false\n")
    write(data, "tables/tags.toml", '[mine]\ntext = "Mine."\nbefore = "team-tag"\n')
    monkeypatch.setattr(addons, "for_session", lambda names: {})
    loaded = config.load()
    assert loaded.problems == []
    assert "team-rule" not in loaded.tables["standards"]
    assert "mine" in loaded.tables["tags"]


def test_add_ons_that_could_not_be_checked_are_a_problem(data, monkeypatch):
    def fail(names):
        raise addons.AddonError("no answer")

    write(data, "settings.toml", 'addons = ["team@m"]\n')
    monkeypatch.setattr(addons, "for_session", fail)
    assert config.load().problems == ["couldn't check add-ons: no answer"]


# ---- the settings command ----


def test_settings_list_says_who_set_what(data, capsys):
    write(data, "tables/standards.toml", "[wip-limit]\non = true\n")
    assert cli.main(["settings", "list"]) == 0
    out = capsys.readouterr().out
    assert "addons = []  (default)" in out
    assert "wip-limit  (the user) At most 2 cards" in out
    assert "silent-cards  (off, default)" in out


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("addons", "[]"),
        ("standards.wip-limit.limit", "2"),
        ("statuses.blocked.name", '"Blocked"'),
    ],
)
def test_settings_get_a_value(data, capsys, name, expected):
    assert cli.main(["settings", "get", name]) == 0
    assert capsys.readouterr().out == f"{expected}\n"


def test_settings_get_a_table_is_toml(data, capsys):
    """Built from the same types, so it can be pasted into the user's own file."""
    assert cli.main(["settings", "get", "statuses"]) == 0
    assert tomllib.loads(capsys.readouterr().out) == config.load().tables["statuses"]


@pytest.mark.parametrize("name", ["nope", "standards.nope", "standards.wip-limit.nope", "addons.x"])
def test_settings_get_something_that_is_not_there(data, capsys, name):
    assert cli.main(["settings", "get", name]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert name in captured.err


def test_the_settings_command_says_problems_on_stderr(data, capsys):
    write(data, "settings.toml", "nope = 1\n")
    assert cli.main(["settings", "get", "addons"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "[]\n"
    assert "no setting called nope" in captured.err
