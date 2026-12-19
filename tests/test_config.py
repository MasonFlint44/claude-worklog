"""Settings and tables: the defaults, the layers, and mistakes that are said and skipped."""

import re
import tomllib
from pathlib import Path

import pytest

from worklog import addons, cli, config, paths
from worklog.data import create

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "plugin" / "config"


@pytest.fixture
def data(tmp_path, monkeypatch):
    folder = tmp_path / "data"
    create(folder)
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


def test_the_skills_a_standard_can_name_are_the_planned_ones():
    """That the standards name only these is checked as they load."""
    design = (ROOT / "docs" / "design.md").read_text()
    run_by_claude = design.split("Run by Claude when they fit:")[1].split("Run only")[0]
    assert set(re.findall(r"`([a-z-]+)`", run_by_claude)) == config.SKILLS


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
    assert "at most 1 at once" in " ".join(loaded.standards("card-plan"))
    assert loaded.tables["standards"]["wip-limit"]["statuses"] == ["in-progress", "review"]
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
    write(data, "tables/tags.toml", '[focus]\nbefore = "lunch"\n')
    assert config.load().owners["tags", "focus"] == "the user"
    assert rows.index("on-call") == rows.index("support") - 1
    assert loaded.problems == []


@pytest.mark.parametrize(
    "text",
    [
        '[a]\ntext = "A"\nbefore = "b"\n[b]\ntext = "B"\n[c]\ntext = "C"\n',
        '[c]\ntext = "C"\n[a]\ntext = "A"\nbefore = "b"\n[b]\ntext = "B"\nbefore = "c"\n',
        '[c]\ntext = "C"\n[b]\ntext = "B"\nbefore = "c"\n[a]\ntext = "A"\nbefore = "b"\n',
        '[c]\ntext = "C"\n[a]\ntext = "A"\nbefore = "c"\n[b]\ntext = "B"\nbefore = "c"\n',
    ],
)
def test_rows_that_move_together_end_up_in_order(data, text):
    write(data, "tables/tags.toml", text)
    loaded = config.load()
    assert list(loaded.tables["tags"])[-3:] == ["a", "b", "c"]
    assert loaded.problems == []


def test_the_last_add_on_listed_wins_over_the_first(data, tmp_path):
    for name, limit in (("one", 3), ("two", 4)):
        table = f"[wip-limit]\non = true\nlimit = {limit}\n"
        write(tmp_path / name, "worklog/tables/standards.toml", table)
    both = {"rules@one": tmp_path / "one", "rules@two": tmp_path / "two"}
    loaded = config.load(both)
    assert loaded.tables["standards"]["wip-limit"]["limit"] == 4
    assert loaded.owners["standards", "wip-limit"] == "the rules@two add-on"


def test_the_statuses_a_standard_covers_are_shown_by_name(data):
    write(
        data,
        "tables/statuses.toml",
        '[review]\non = false\n[dev]\nname = "Dev Testing"\n[uat]\nname = "UAT"\n',
    )
    write(
        data,
        "tables/standards.toml",
        '[wip-limit]\non = true\nstatuses = ["in-progress", "review", "dev", "uat"]\n',
    )
    loaded = config.load()
    assert "status In Progress, Dev Testing or UAT:" in " ".join(loaded.standards())
    assert loaded.problems == []


@pytest.mark.parametrize("layer", ["user", "add-on"])
def test_a_standard_can_be_reworded_without_its_number(data, team, layer):
    text = '[wip-limit]\non = true\ntext = "One card at a time."\n'
    if layer == "user":
        write(data, "tables/standards.toml", text)
    else:
        write(team, "worklog/tables/standards.toml", text)
    loaded = config.load({"team@m": team} if layer == "add-on" else {})
    assert "One card at a time." in loaded.standards()
    assert loaded.problems == []


@pytest.mark.parametrize("name", ["max_days", "max-days"])
def test_a_number_can_be_zero_and_have_a_hyphen(data, name):
    text = f'[mine]\ntext = "Up to {{{name}}} days."\n{name} = 0\n'
    write(data, "tables/standards.toml", text)
    loaded = config.load()
    assert "Up to 0 days." in loaded.standards()
    assert loaded.problems == []


def test_double_braces_are_plain_ones(data):
    write(data, "tables/standards.toml", '[mine]\ntext = "Branches are {{card}}-{{title}}."\n')
    loaded = config.load()
    assert "Branches are {card}-{title}." in loaded.standards()
    assert loaded.problems == []


def test_a_standard_can_name_an_add_ons_skill(data, team):
    (team / "skills" / "team-deploy").mkdir(parents=True)
    write(team, "worklog/tables/standards.toml", '[x]\ntext = "X"\nskills = ["team-deploy"]\n')
    assert config.load({"team@m": team}).problems == []


def test_hidden_files_are_not_tables(data):
    write(data, "tables/._standards.toml", "x")
    write(data, "tables/notes.md", "x")
    assert config.load().problems == []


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
        ("tables/standards.toml", "[wip-limit]\nlimit = '3'", "limit has to be a whole number"),
        ("tables/standards.toml", "[x]\ntext = 3", "text has to be text"),
        ("tables/standards.toml", "[silent-cards]\nskills = ['daily-warp']", "there: daily-warp"),
        ("tables/standards.toml", "[silent-cards]\nstatuses = ['reviw']", "there: reviw"),
        ("tables/statuses.toml", "[review]\nwipe = 1", "no field called wipe"),
        ("tables/tags.toml", "[focus]\nlimit = 1", "no field called limit"),
        ("tables/tags.toml", '["focus!"]\ntext = "x"', "focus! isn't a row"),
        ("standards.toml", "[wip-limit]\non = true", "move it into tables/"),
        ("tables/standards.toml", "[wip-limit]\nonn = true", "no field called onn"),
        ("tables/standards.toml", '[wip-limit]\non = "yes"', "on has to be true or false"),
        ("tables/standards.toml", "[wip-limits]\non = true", "a new row needs text"),
        ("tables/standards.toml", "on = true", "on isn't a row"),
        ("tables/tags.toml", '["My Tag"]\ntext = "x"', "My Tag isn't a row"),
        ("tables/tags.toml", '[focus]\nbefore = "nope"', "can't go before nope"),
        (
            "tables/tags.toml",
            '[focus]\nbefore = "focus"',
            "can't place focus: `before` goes in a circle",
        ),
        (
            "tables/tags.toml",
            '[focus]\nbefore = "lunch"\n[lunch]\nbefore = "focus"',
            "can't place focus, lunch",
        ),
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
    if "there: " in problem:  # a name that isn't there is kept, and matches nothing
        return
    assert loaded.owners == before.owners
    for table, rows in before.tables.items():
        assert list(loaded.tables[table].items()) == list(rows.items())  # the order too


def test_a_new_standard_missing_its_number_is_said(data):
    write(data, "tables/standards.toml", '[x]\ntext = "{n} a day"\n')
    loaded = config.load()
    assert len(loaded.problems) == 1
    assert "standards.toml: x uses {n} in its text but doesn't set n" in loaded.problems[0]
    assert "{n} a day" in loaded.standards()


def test_a_standard_with_no_status_left_is_said(data):
    write(data, "tables/statuses.toml", "[in-progress]\non = false\n[review]\non = false\n")
    assert config.load().problems == []  # both standards that name them are off
    write(data, "tables/standards.toml", "[wip-limit]\non = true\n")
    loaded = config.load()
    assert len(loaded.problems) == 1
    assert "wip-limit has no status that's on" in loaded.problems[0]
    assert not any("{statuses}" in text for text in loaded.standards())


def test_an_add_on_with_nothing_for_worklog_is_said(data, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    assert (
        "the other add-on has nothing in worklog/ or" in config.load({"other@m": other}).problems[0]
    )
    (other / "skills" / "x").mkdir(parents=True)
    assert config.load({"other@m": other}).problems == []


def test_an_add_on_folder_that_cannot_be_read_is_said_once(data, tmp_path):
    (tmp_path / "worklog").write_text("not a folder")
    problems = config.load({"team@m": tmp_path}).problems
    assert len(problems) == len(set(problems))
    assert all(problem.startswith("couldn't read") for problem in problems)


def test_a_new_row_with_a_mistake_in_what_it_needs_is_left_out(data):
    write(data, "tables/standards.toml", '[x]\ntext = 3\nskills = ["deploy"]\n')
    loaded = config.load()
    assert "x" not in loaded.tables["standards"]
    assert len(loaded.problems) == 1


def test_a_mistake_names_the_file_it_is_in(data, team):
    """Not the last file to change the row."""
    write(team, "worklog/tables/standards.toml", '[x]\ntext = "X"\nskills = ["nope"]\n')
    write(data, "tables/standards.toml", "[x]\non = true\n")
    (problem,) = config.load({"team@m": team}).problems
    assert problem.startswith(str(team))


def test_a_toml_mistake_gives_its_line(data):
    write(data, "settings.toml", "\n\n\naddons = oops\n")
    assert "at line 4" in config.load().problems[0]


@pytest.mark.parametrize("name", ["settings.toml", "tables/tags.toml", "tables"])
def test_a_link_to_nothing_is_said(data, name):
    (data / name).parent.mkdir(exist_ok=True)
    (data / name).symlink_to(data / "gone")
    (problem,) = config.load().problems
    assert "links to something that isn't there" in problem


def test_the_rest_of_a_row_with_a_mistake_still_counts(data):
    write(data, "tables/standards.toml", "[wip-limit]\non = true\nlimit = '3'\n")
    loaded = config.load()
    assert len(loaded.problems) == 1
    assert "at most 2 at once" in " ".join(loaded.standards())


def test_an_add_on_cannot_set_what_is_the_users(team):
    write(team, "worklog/settings.toml", 'addons = ["other@m"]\nday_starts = "04:00"\n')
    loaded = config.load({"team@m": team})
    assert loaded.settings["addons"].value == []
    assert loaded.settings["day_starts"].value == "06:00"
    assert "only the user can set addons" in loaded.problems[0]
    assert "only the user can set day_starts" in loaded.problems[1]


# ---- add-ons that aren't there ----


@pytest.mark.parametrize(
    "others",
    [pytest.param([], id="it's the only one"), pytest.param(["on@m"], id="another is on")],
)
def test_changes_for_an_add_on_that_is_off_wait_for_it(data, team, monkeypatch, capsys, others):
    """It can be off in this project only. `settings list` shows them, in case of a typo."""
    (team / "worklog" / "skills").mkdir()
    write(data, "settings.toml", f"addons = {[*others, 'team@m']}\n")
    write(data, "tables/standards.toml", "[team-rule]\nlimit = 4\n")
    write(data, "tables/tags.toml", '[mine]\ntext = "Mine."\nbefore = "team-tag"\n')
    monkeypatch.setattr(addons, "for_session", lambda names: dict.fromkeys(others, team))
    loaded = config.load()
    assert loaded.problems == []
    assert "team-rule" not in loaded.tables["standards"]
    assert "mine" in loaded.tables["tags"]
    cli.main(["settings", "list"])
    unused = capsys.readouterr().out.split("# Not in use")[1]
    assert all(name in unused for name in ("team@m", "team-rule", "team-tag"))


def test_standards_about_an_add_on_that_is_off_wait_for_it(data, monkeypatch, capsys):
    write(data, "settings.toml", 'addons = ["team@m"]\n')
    write(
        data,
        "tables/standards.toml",
        '[wip-limit]\non = true\nstatuses = ["uat"]\npoints = 5\nskills = ["team-skill"]\n',
    )
    monkeypatch.setattr(addons, "for_session", lambda names: {})
    loaded = config.load()
    assert loaded.problems == []
    assert len(loaded.waiting) == 3
    cli.main(["settings", "list"])
    assert "wip-limit  (not in use, the user)" in capsys.readouterr().out
    assert not any("{statuses}" in text for text in loaded.standards())


@pytest.mark.parametrize(
    ("settings", "shown"), [('["team@m"]', "\nteam@m"), ('["team"]', "team-rule isn't in")]
)
def test_settings_list_shows_either_kind_of_thing_not_in_use(
    data, monkeypatch, capsys, settings, shown
):
    write(data, "settings.toml", f"addons = {settings}\n")
    if "rule" in shown:
        write(data, "tables/standards.toml", "[team-rule]\non = false\n")
    monkeypatch.setattr(addons, "for_session", lambda names: {})
    cli.main(["settings", "list"])
    assert shown in capsys.readouterr().out.split("# Not in use")[1]


def test_typos_are_said_when_every_add_on_is_on(data, team, monkeypatch):
    (team / "worklog" / "skills").mkdir()
    write(data, "settings.toml", 'addons = ["team@m", "team@m"]\n')
    write(data, "tables/standards.toml", "[wip-limits]\non = true\n")
    monkeypatch.setattr(addons, "for_session", lambda names: dict.fromkeys(names, team))
    loaded = config.load()
    assert "wip-limits isn't in the standards table" in loaded.problems[0]
    assert loaded.waiting == []


@pytest.mark.parametrize("text", ['addons = "team@m"', "addons = [1]", 'addons = ["team"]', "x ="])
def test_a_mistake_in_the_list_is_the_only_one_said(data, text):
    """Which rows are an add-on's isn't known then."""
    write(data, "settings.toml", text)
    write(data, "tables/standards.toml", "[team-rule]\non = false\n")
    loaded = config.load()
    assert len(loaded.problems) == 1
    assert "settings.toml" in loaded.problems[0]
    assert "team-rule" in loaded.waiting[0]


def test_add_ons_that_could_not_be_checked_are_a_problem(data, monkeypatch, capsys):
    def fail(names):
        raise addons.AddonError("no answer")

    write(data, "settings.toml", 'addons = ["team@m"]\n')
    monkeypatch.setattr(addons, "for_session", fail)
    assert config.load().problems == ["couldn't check add-ons: no answer"]
    cli.main(["settings", "list"])
    assert "for an add-on that couldn't be checked" in capsys.readouterr().out


# ---- the settings command ----


def test_settings_list_says_who_set_what(data, capsys):
    write(data, "tables/standards.toml", "[wip-limit]\non = true\n")
    assert cli.main(["settings", "list"]) == 0
    out = capsys.readouterr().out
    assert "addons = []  (default)" in out
    assert "wip-limit  (the user) Cards with the status" in out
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


def test_settings_get_shows_accents_as_written(data, capsys):
    write(data, "tables/tags.toml", '[cafe]\ntext = "Café"\n')
    cli.main(["settings", "get", "tags.cafe.text"])
    assert capsys.readouterr().out == '"Café"\n'


def test_settings_get_a_row_is_only_that_row(data, capsys):
    assert cli.main(["settings", "get", "statuses.blocked"]) == 0
    out = capsys.readouterr().out
    assert tomllib.loads(out) == {"blocked": config.load().tables["statuses"]["blocked"]}
    assert not out.endswith("\n\n")


def test_settings_get_a_table_is_toml(data, capsys):
    assert cli.main(["settings", "get", "statuses"]) == 0
    assert tomllib.loads(capsys.readouterr().out) == config.load().tables["statuses"]


@pytest.mark.parametrize("name", ["nope", "standards.nope", "statuses.review.gate", "addons.x"])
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
