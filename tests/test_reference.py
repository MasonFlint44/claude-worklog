"""People, projects, channels and meetings: `worklog project`, `worklog channels`, `worklog
meetings`, and what a card says about them.

Today is Friday 2026-03-20."""

from datetime import datetime

import pytest

from worklog import cli, clock, config, data, reference_commands

PEOPLE = """[robin]
name = "Robin"
text = "Runs export."
updates = "A direct message."
[sam]
name = "Sam"
text = "Decides what's next."
"""
PROJECTS = """[export]
name = "Export"
text = "Files out."
tell = ["robin"]
[site]
name = "Site"
"""
CHANNELS = """[team]
name = "#team"
text = "Everyone."
posts = ["standup", "known-issue"]
[export-team]
name = "#export-team"
posts = ["known-issue", "blocked"]
projects = ["export"]
"""
MEETINGS = """[sync]
name = "Export weekly  Sync"
text = "Where it stands."
people = ["robin", "sam"]
project = "export"
prep = "What moved."
prep_minutes = 10
[chat]
name = "Team chat"
[review]
name = "Big review"
prep = "Slides."
prep_days = 3
[retro]
name = "Retro"
prep = "One thing."
prep_days = 0
"""


@pytest.fixture
def empty(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    moment = datetime.fromisoformat("2026-03-20T10:00:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: moment)
    return tmp_path / "log"


@pytest.fixture
def root(empty):
    write(empty, people=PEOPLE, projects=PROJECTS, channels=CHANNELS, meetings=MEETINGS)
    return empty


def write(root, **tables):
    (root / "tables").mkdir(exist_ok=True)
    for name, text in tables.items():
        (root / "tables" / f"{name}.toml").write_text(text)


def run(capsys, *args):
    """The command's lines, which it has to have worked for."""
    assert cli.main(list(args)) == 0, capsys.readouterr().err
    out, err = capsys.readouterr()
    assert err == ""
    return out.splitlines()


def refused(capsys, *args, code=1):
    assert cli.main(list(args)) == code
    out, err = capsys.readouterr()
    assert out == ""
    return err


# ---- a card's project ----


def test_a_card_says_who_hears_that_its_date_moved(root, capsys):
    (root / "settings.toml").write_text('tell = ["sam"]\n')
    said = run(capsys, "card", "add", "EX-1", "Button", "--project", "export")
    assert said[2:] == [
        "- Project: Export",
        "- Tell Robin when a date moves. Updates: A direct message.",
    ]
    assert run(capsys, "card", "add", "EX-2", "Page", "--project", "site")[-1] == (
        "- Tell Sam when a date moves."
    )
    assert run(capsys, "card", "add", "EX-3", "Other")[2:] == ["- Tell Sam when a date moves."]
    said = run(capsys, "card", "edit", "EX-1", "--project", "none")
    assert said[2:] == ["- Tell Sam when a date moves."]
    assert "2. Fri 2026-03-20 edit, project cleared" in run(capsys, "card", "show", "EX-1")
    assert not any("Tell" in line for line in run(capsys, "card", "close", "EX-3"))


def test_without_anyone_to_tell_a_card_says_nothing_of_it(root, capsys):
    assert run(capsys, "card", "add", "EX-1", "Button") == ["EX-1: Button", "- Not started."]


def test_a_card_cannot_have_a_project_that_is_not_there(root, capsys):
    problem = refused(capsys, "card", "add", "EX-1", "Button", "--project", "exprt")
    assert "no project called exprt, only export, site" in problem
    assert "no project called none" in refused(
        capsys, "card", "add", "EX-1", "Button", "--project", "none"
    )
    run(capsys, "card", "add", "EX-1", "Button")
    assert "called x" in refused(capsys, "card", "edit", "EX-1", "--project", "x")


def test_a_project_that_is_gone_still_shows(root, capsys):
    run(capsys, "card", "add", "EX-1", "Button", "--project", "site")
    write(root, projects="", channels="", meetings="")
    assert "- Project: site" in run(capsys, "card", "show", "EX-1")


def test_a_card_has_its_link(root, capsys):
    (root / "settings.toml").write_text('card_link = "https://example.com/{card}?a={b}"\n')
    said = run(capsys, "card", "add", "EX-1", "Button")
    assert "- https://example.com/EX-1?a={b}" in said


# ---- projects ----


def test_the_projects(root, capsys):
    run(capsys, "project", "notes", "site")
    (root / "projects" / "old.md").write_text("x")
    assert run(capsys, "project", "list") == [
        "| Project | Name | About | Told of moved dates | Notes |",
        "| --- | --- | --- | --- | --- |",
        "| export | Export | Files out. | Robin | no |",
        "| site | Site |  |  | yes |",
        "There are notes for old, not in the projects table.",
    ]


def test_a_project_and_what_it_has(root, capsys):
    run(capsys, "card", "add", "EX-2", "Button", "--project", "export")
    run(capsys, "card", "add", "EX-1", "Page", "--project", "export")
    run(capsys, "card", "add", "EX-3", "Old", "--project", "export")
    run(capsys, "card", "close", "EX-3")
    run(capsys, "card", "add", "EX-4", "Elsewhere")
    assert run(capsys, "project", "show", "export") == [
        "Export: Files out.",
        "- Tell Robin when a date moves. Updates: A direct message.",
        "- #export-team takes: Known issue, Blocked card.",
        "- Meeting: Export weekly  Sync",
        "- EX-1: Page (not started)",
        "- EX-2: Button (not started)",
        "- It has no notes yet.",
    ]
    assert run(capsys, "project", "show", "site") == [
        "Site",
        "- Nobody is named to hear when a card's date moves.",
        "- It has no notes yet.",
    ]


def test_notes_are_made_once_and_kept(root, capsys):
    path, new = run(capsys, "project", "notes", "export")
    assert path == str(root / "projects" / "export.md")
    assert new == "They're new, with only headings so far."
    notes = root / "projects" / "export.md"
    assert notes.read_text().startswith("# Export\n")
    notes.write_text("Mine.")
    assert run(capsys, "project", "notes", "export") == [path]
    assert notes.read_text() == "Mine."
    assert f"- Notes: {path}" in run(capsys, "project", "show", "export")


def test_notes_that_link_to_nothing_are_not_written_over(root, capsys):
    (root / "projects").mkdir()
    link = root / "projects" / "export.md"
    link.symlink_to(root / "elsewhere.md")
    assert run(capsys, "project", "notes", "export") == [str(link)]
    assert not (root / "elsewhere.md").exists()


def test_a_project_that_is_not_there(root, empty, capsys):
    assert "only export, site" in refused(capsys, "project", "show", "nope")
    assert "only export, site" in refused(capsys, "project", "notes", "../x")
    write(root, projects="", channels="", meetings="")
    assert "none in the projects table yet" in refused(capsys, "project", "show", "nope")
    assert run(capsys, "project", "list") == ["There are no projects in the projects table yet."]


# ---- channels ----


def test_the_channels(root, capsys):
    assert run(capsys, "channels")[2:] == [
        "| #team | Everyone. | Standup, Known issue | every one |",
        "| #export-team |  | Known issue, Blocked card | Export |",
    ]


def test_where_a_post_goes(root, capsys):
    about = "Something is wrong, who it affects and what's being done."
    assert run(capsys, "channels", "known-issue") == [
        f"Known issue: {about}",
        "- #team: Everyone.",
        "Only for a project:",
        "- #export-team (Export)",
    ]
    both = [f"Known issue for Export: {about}", "- #team: Everyone.", "- #export-team"]
    assert run(capsys, "channels", "known-issue", "--project", "export") == both
    run(capsys, "card", "add", "EX-1", "Button", "--project", "export")
    assert run(capsys, "channels", "known-issue", "--card", "ex-1") == both
    site = run(capsys, "channels", "known-issue", "--project", "site")
    assert site[1:] == ["- #team: Everyone."]


def test_a_post_no_channel_takes(root, capsys):
    asks = "No channel takes that yet. Ask the user where it goes, and offer to add it"
    assert run(capsys, "channels", "time-off")[1].startswith(asks)
    assert run(capsys, "channels", "blocked", "--project", "site")[1].startswith(asks)
    assert run(capsys, "channels", "blocked")[1:] == [
        "Only for a project:",
        "- #export-team (Export)",
    ]


def test_channel_mistakes(root, capsys):
    assert "called nope, only standup, review" in refused(capsys, "channels", "nope")
    assert "EX-9 isn't in worklog yet" in refused(capsys, "channels", "review", "--card", "EX-9")
    assert "called x" in refused(capsys, "channels", "review", "--project", "x")


# ---- meetings ----


def test_the_meetings(root, capsys):
    assert run(capsys, "meetings")[2:] == [
        "| Export weekly  Sync | Robin, Sam | Export | What moved. (10 min)"
        " | 1 working day before |",
        "| Team chat |  |  | none |  |",
        "| Big review |  |  | Slides. | 3 working days before |",
        "| Retro |  |  | One thing. | the same day |",
    ]


def test_what_a_meeting_needs(root, capsys):
    """The prep for a Monday is due the Friday before."""
    assert run(capsys, "meetings", " export weekly sync", "--on", "2026-03-23") == [
        "Export weekly  Sync, Mon 2026-03-23: Where it stands.",
        "- With: Robin, Sam",
        "- Project: Export",
        "- Prep, due Fri 2026-03-20: What moved. (10 min)",
    ]
    review = run(capsys, "meetings", "Big review", "--on", "2026-03-24")
    assert review[1:] == ["- Prep, due Thu 2026-03-19: Slides."]
    retro = run(capsys, "meetings", "Retro", "--on", "2026-03-24")
    assert retro[1:] == ["- Prep, due Tue 2026-03-24: One thing."]
    chat = run(capsys, "meetings", "Team chat", "--on", "2026-03-24")
    assert chat[1:] == ["- It needs no prep."]


def test_a_meeting_that_is_not_there(root, capsys):
    said = run(capsys, "meetings", "Lunch", "--on", "2026-03-24")
    assert said == ["Lunch isn't in the meetings table, so what it needs isn't known."]
    assert "isn't a date" in refused(capsys, "meetings", "Retro", "--on", "Tuesday")


# ---- without any, and used wrong ----


def test_none_of_them_yet(empty, capsys):
    assert run(capsys, "channels") == ["There are no channels in the channels table yet."]
    assert run(capsys, "meetings") == ["There are no meetings in the meetings table yet."]


@pytest.mark.parametrize(
    "args",
    [
        ("project",),
        ("project", "show"),
        ("project", "list", "x"),
        ("project", "list", "--on", "2026-03-20"),
        ("project", "show", "export", "--card", "EX-1"),
        ("project", "notes", "export", "--card", "EX-1"),
        ("channels", "--project", "export"),
        ("channels", "review", "--project", "export", "--card", "EX-1"),
        ("channels", "review", "--on", "2026-03-20"),
        ("meetings", "Retro"),
        ("meetings", "--on", "2026-03-20"),
        ("meetings", "Retro", "--card", "EX-1"),
        ("meetings", "Retro", "--nope", "x"),
    ],
)
def test_used_wrong(root, capsys, args):
    assert "worklog project list" in refused(capsys, *args, code=2)


def test_every_command_is_in_the_help():
    for command in reference_commands.COMMANDS:
        assert f"\nworklog {command} " in cli.__doc__


# ---- mistakes in the tables ----


@pytest.mark.parametrize(
    ("tables", "problem"),
    [
        (
            {"projects": '[a]\nname = "A"\ntell = ["nope"]'},
            "a names nope, which isn't there in the people",
        ),
        (
            {"channels": '[a]\nname = "A"\nposts = ["nope"]'},
            "a names nope, which isn't there in the posts",
        ),
        ({"channels": '[a]\nname = "A"\nprojects = ["x"]'}, "x, which isn't there in the projects"),
        ({"meetings": '[a]\nname = "A"\nproject = "x"'}, "x, which isn't there in the projects"),
        ({"meetings": '[a]\nname = "A"\npeople = ["x"]'}, "x, which isn't there in the people"),
        ({"meetings": '[a]\nname = "A"\nprep_days = 21'}, "prep_days has to be from 0 to 20"),
        ({"meetings": '[a]\nname = "A"\nprep_minutes = 0'}, "prep_minutes has to be from 1 to 480"),
        (
            {
                "people": '[a]\nname = "A"\ntext = "x"\non = false',
                "projects": '[p]\nname = "P"\ntell = ["a"]',
            },
            "p names a, which is off in the people table",
        ),
    ],
)
def test_mistakes_are_said(empty, tables, problem):
    write(empty, **tables)
    (said,) = config.load().problems
    assert problem in said


def test_a_row_that_is_off_is_not_checked(empty):
    write(empty, projects='[a]\nname = "A"\ntell = ["nope"]\non = false\n')
    assert config.load().problems == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ('tell = ["nope"]', "tell names nope, which isn't there in the people table"),
        ('card_link = "https://example.com"', "card_link needs {card}"),
    ],
)
def test_mistakes_in_the_settings(empty, text, problem):
    (empty / "settings.toml").write_text(text)
    loaded = config.load()
    assert [problem in said for said in loaded.problems] == [True]
    assert loaded.settings["card_link"].value == ""


def test_what_a_missing_add_on_may_have_waits(empty):
    (empty / "settings.toml").write_text('addons = ["team@tools"]\ntell = ["nope"]\n')
    loaded = config.load({})
    assert loaded.problems == []
    assert any("tell names nope" in line for line in loaded.waiting)


def test_an_add_on_brings_its_channels(empty, tmp_path):
    write(empty, projects=PROJECTS, people=PEOPLE)
    folder = tmp_path / "team" / "worklog" / "tables"
    folder.mkdir(parents=True)
    (folder / "channels.toml").write_text(CHANNELS)
    (empty / "settings.toml").write_text('addons = ["team@tools"]\n')
    loaded = config.load({"team@tools": tmp_path / "team"})
    assert loaded.problems == []
    assert list(loaded.rows("channels")) == ["team", "export-team"]
