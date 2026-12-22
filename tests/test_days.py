"""The calendar, the usual week and the hours, and `worklog dates`.

2026-03-10 is a Tuesday."""

import random
from datetime import date, datetime, timedelta

import pytest

from worklog import addons, cli, clock, config, data, days

FULL = "kind = 'time-off'\nstart_date = 2026-03-10\n"


@pytest.fixture
def root(tmp_path, monkeypatch):
    data.create(tmp_path / "log")
    monkeypatch.setenv("WORKLOG_HOME", str(tmp_path / "log"))
    moment = datetime.fromisoformat("2026-03-10T10:00:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: moment)
    return tmp_path / "log"


def table(root, name, text):
    (root / "tables").mkdir(parents=True, exist_ok=True)
    (root / "tables" / f"{name}.toml").write_text(text)


def loaded():
    settings = config.load()
    assert settings.problems == []
    return settings


def march(day):
    return date(2026, 3, day)


def hours(day):
    return [f"{start:%H:%M}-{end:%H:%M}" for start, end in day.hours]


def dates(capsys, *args):
    assert cli.main(["dates", *args]) == 0
    return capsys.readouterr().out.splitlines()


# ---- one day ----


def test_a_usual_week(root):
    found = [days.on(loaded(), march(day)) for day in range(9, 16)]
    assert [day.works for day in found] == [True] * 5 + [False] * 2
    assert hours(found[0]) == ["09:00-17:00"]
    assert found[6].hours == []


def test_one_weekday_can_differ(root):
    table(root, "weekdays", "[monday]\nends = '15:30'\n[friday]\non = false\n[sunday]\non = true\n")
    settings = loaded()
    assert hours(days.on(settings, march(9))) == ["09:00-15:30"]
    assert hours(days.on(settings, march(10))) == ["09:00-17:00"]
    assert not days.on(settings, march(13)).works
    assert days.on(settings, march(15)).works


def test_a_shift_that_ends_after_midnight(root):
    table(root, "weekdays", "[monday]\nstarts = '18:00'\nends = '02:00'\n")
    ((start, end),) = days.on(loaded(), march(9)).hours
    assert (start.day, end.day, (end - start).total_seconds()) == (9, 10, 8 * 3600)


@pytest.mark.parametrize(
    ("day_starts", "ends"), [("04:00", "04:00"), ("06:00", "06:00"), ("00:00", "00:00")]
)
def test_a_shift_that_ends_as_the_next_day_starts(root, day_starts, ends):
    (root / "settings.toml").write_text(f'day_starts = "{day_starts}"\n')
    table(root, "weekdays", f"[monday]\nstarts = '20:00'\nends = '{ends}'\n")
    ((start, end),) = days.on(loaded(), march(9)).hours
    assert end.date() == march(10)
    assert (end - start).total_seconds() == (4 + int(ends[:2])) * 3600


def test_a_day_that_starts_after_work_does_is_said_once(root):
    (root / "settings.toml").write_text('day_starts = "10:00"\n')
    settings = config.load()
    assert len(settings.problems) == 1
    assert "day_starts is 10:00, after work starts on monday, tuesday," in settings.problems[0]
    assert "saturday" not in settings.problems[0]
    ((start, end),) = days.on(settings, march(10)).hours
    assert (start.hour, (end - start).total_seconds()) == (9, 8 * 3600)


@pytest.mark.parametrize(
    ("kind", "allowed"),  # works, cards, releases, risky_releases
    [
        ("holiday", (False, False, False, False)),
        ("time-off", (False, False, False, False)),
        ("freeze", (True, True, False, False)),
        ("caution", (True, True, True, False)),
        ("key-date", (True, True, True, True)),
        ("hack-day", (True, False, True, True)),
    ],
)
def test_what_each_kind_rules_out(root, kind, allowed):
    table(root, "day-kinds", "[hack-day]\ntext = 'Other work.'\ncards = false\n")
    table(
        root, "calendar", f"[x]\nkind = '{kind}'\nstart_date = 2026-03-10\nend_date = 2026-03-11\n"
    )
    for day in (10, 11):
        found = days.on(loaded(), march(day))
        assert (found.works, found.cards, found.releases, found.risky_releases) == allowed
        assert found.dates == ["x"]
    for day in (9, 12):
        assert days.on(loaded(), march(day)).risky_releases
        assert days.on(loaded(), march(day)).dates == []


def test_what_one_kind_rules_out_stays_out(root):
    day = "start_date = 2026-03-10\n"
    rows = f"[a]\nkind = 'freeze'\n{day}[b]\nkind = 'caution'\n{day}"
    table(root, "calendar", rows)
    found = days.on(loaded(), march(10))
    assert (found.works, found.releases) == (True, False)


@pytest.mark.parametrize(
    ("times", "left"),
    [
        ("start_time = '14:00'", ["09:00-14:00"]),
        ("end_time = '11:00'", ["11:00-17:00"]),
        ("start_time = '11:00'\nend_time = '13:30'", ["09:00-11:00", "13:30-17:00"]),
        ("start_time = '07:00'\nend_time = '10:00'", ["10:00-17:00"]),
        ("start_time = '18:00'\nend_time = '19:00'", ["09:00-17:00"]),
        ("start_time = '07:00'\nend_time = '08:00'", ["09:00-17:00"]),
        ("start_time = '08:00'\nend_time = '18:00'", []),
        ("start_time = '17:00'", ["09:00-17:00"]),
        ("start_time = '16:00'\nend_time = '04:00'", ["09:00-16:00"]),
    ],
)
def test_off_for_part_of_a_day(root, times, left):
    table(root, "calendar", f"[x]\n{FULL}{times}\n")
    found = days.on(loaded(), march(10))
    assert hours(found) == left
    assert found.works is bool(left)


def test_two_absences_in_one_day(root):
    rows = f"[a]\n{FULL}start_time = '10:00'\nend_time = '11:00'\n[b]\n{FULL}start_time = '15:00'\n"
    table(root, "calendar", rows)
    assert hours(days.on(loaded(), march(10))) == ["09:00-10:00", "11:00-15:00"]


def test_a_row_or_a_kind_that_is_off_does_nothing(root):
    table(
        root, "calendar", f"[x]\n{FULL}on = false\n[y]\nkind = 'freeze'\nstart_date = 2026-03-10\n"
    )
    table(root, "day-kinds", "[freeze]\non = false\n")
    found = days.on(loaded(), march(10))
    assert found.risky_releases
    assert found.dates == []


def test_a_team_sets_the_dates_and_the_user_has_the_last_word(root, tmp_path):
    team = tmp_path / "team"
    rows = (
        "[spring]\nkind = 'holiday'\nstart_date = 2026-03-10\n"
        "[f]\nkind = 'freeze'\nstart_date = 2026-03-11\n"
    )
    table(team / "worklog", "calendar", rows)
    (root / "settings.toml").write_text('addons = ["team@m"]\n')
    table(root, "calendar", "[spring]\non = false\n")
    settings = config.load({"team@m": team})
    assert settings.problems == []
    assert days.on(settings, march(10)).works
    assert not days.on(settings, march(11)).releases


def test_the_settings_show_the_calendar(root, capsys):
    table(root, "calendar", f"[x]\n{FULL}start_time = '14:00'\n")
    cli.main(["settings", "list"])
    out = capsys.readouterr().out
    assert "x  (the user) kind time-off, start_date 2026-03-10, start_time 14:00" in out
    assert "sunday  (off, default) starts 09:00, ends 17:00" in out
    assert cli.main(["settings", "get", "calendar.x"]) == 0
    assert "start_date = 2026-03-10\n" in capsys.readouterr().out


# ---- mistakes ----


@pytest.mark.parametrize(
    ("name", "text", "problem"),
    [
        ("weekdays", "[funday]\nstarts = '09:00'\nends = '10:00'\n", "isn't a day of the week"),
        ("weekdays", "[firday]\non = false\n", "isn't a day of the week"),
        ("weekdays", "[monday]\nstarts = '18:00'\n", "monday starts at 18:00 and ends at 17:00"),
        ("weekdays", "[monday]\nstarts = 9\n", 'has to be a time in quotes, such as "06:00"'),
        ("weekdays", "[monday]\nends = 15:30:00\n", "has to be a time in quotes"),
        ("weekdays", "[monday]\nends = '15:30'\nstart = '08:00'\n", "no field called start"),
        ("calendar", "[x]\nkind = 'holiday'\n", "a new row needs start_date"),
        ("calendar", f"[x]\n{FULL}start_time = '2pm'\n", "start_time has to be a time in quotes"),
        ("calendar", f"[x]\n{FULL}start_time = '00:00'\n", "has the time 00:00, before the day"),
        ("calendar", f"[x]\n{FULL}end_time = '04:00'\n", "for the whole day, leave the time out"),
        ("day-kinds", "[hack]\ntext = 'x'\ncard = false\n", "no field called card"),
        ("calendar", f"[x]\n{FULL}untl = '11:00'\n", "no field called untl"),
        (
            "calendar",
            f"[x]\n{FULL}end_date = '2026-03-13'\n",
            "end_date has to be a date without quotes",
        ),
        ("calendar", "[x]\nkind = 'holiday'\nstart_date = '2026-03-10'\n", "a date without quotes"),
        ("calendar", "[x]\nkind = 'holiday'\nstart_date = 2026-03-10T10:00:00\n", "a date without"),
        ("calendar", "[x]\nkind = 'hoilday'\nstart_date = 2026-03-10\n", "a kind that isn't there"),
        ("calendar", f"[x]\n{FULL}end_date = 2026-03-09\n", "x ends before it starts"),
        (
            "calendar",
            f"[x]\n{FULL}end_date = 2026-03-11\nstart_time = '12:00'\n",
            "only for one day",
        ),
        (
            "calendar",
            f"[x]\n{FULL}start_time = '12:00'\nend_time = '11:00'\n",
            "starts at 12:00 and ends",
        ),
        (
            "calendar",
            "[x]\nkind = 'freeze'\nstart_date = 2026-03-10\nstart_time = '12:00'\n",
            "only for being off",
        ),
    ],
)
def test_a_mistake_is_said_and_the_day_is_as_usual(root, name, text, problem):
    table(root, name, text)
    settings = config.load()
    assert len(settings.problems) == 1
    assert problem in settings.problems[0]
    assert settings.problems[0].startswith(f"{root}/tables/{name}.toml: ")
    assert list(settings.tables["weekdays"]) == list(config.WEEKDAYS)
    assert settings.tables["calendar"] == {}
    assert "hack" not in settings.tables["day-kinds"]
    for day in (9, 10):
        found = days.on(settings, march(day))
        assert hours(found) == ["09:00-17:00"]
        assert found.risky_releases


@pytest.mark.parametrize(
    "change",
    [
        "end_date = 2026-03-09",
        "kind = 'hoilday'",
        "start_time = '12:00'",
        "end_date = 'x'",
        "start_date = 2026-03-12",
    ],
)
def test_a_mistake_in_changing_a_teams_row_leaves_it_as_it_was(root, tmp_path, change):
    team = tmp_path / "team"
    rows = "[x]\nkind = 'holiday'\nstart_date = 2026-03-10\nend_date = 2026-03-11\n"
    table(team / "worklog", "calendar", rows)
    table(team / "worklog", "weekdays", "[thursday]\nstarts = '07:00'\nends = '15:00'\n")
    (root / "settings.toml").write_text('addons = ["team@m"]\n')
    table(root, "calendar", f"[x]\n{change}\n")
    table(root, "weekdays", "[thursday]\nstarts = '16:00'\n")
    settings = config.load({"team@m": team})
    assert len(settings.problems) == 2
    assert all(problem.startswith(f"{root}/tables/") for problem in settings.problems)
    assert [days.on(settings, march(day)).works for day in (9, 10, 11)] == [True, False, False]
    assert hours(days.on(settings, march(12))) == ["07:00-15:00"]


def test_a_kind_can_be_the_users_own_and_change_a_teams(root, tmp_path):
    """Kinds are read first, from everyone."""
    team = tmp_path / "team"
    table(team / "worklog", "calendar", "[x]\nkind = 'retreat'\nstart_date = 2026-03-10\n")
    (root / "settings.toml").write_text('addons = ["team@m"]\n')
    table(root, "day-kinds", "[retreat]\ntext = 'Away together.'\ncards = false\n")
    settings = config.load({"team@m": team})
    assert settings.problems == []
    assert not days.on(settings, march(10)).cards


def test_dates_an_add_on_would_bring_are_said_to_be_missing(root, capsys, monkeypatch):
    (root / "settings.toml").write_text('addons = ["team@m"]\n')
    table(root, "calendar", "[x]\nkind = 'hack-day'\nstart_date = 2026-03-10\n")
    monkeypatch.setattr(addons, "for_session", lambda names: {})
    said = dates(capsys, "count", "2026-03-09", "2026-03-11")
    assert said[1] == "Any dates from add-ons that aren't on here weren't counted: team@m."
    assert "x has a kind that isn't there: hack-day" in said[2]
    table(root, "day-kinds", "[freez]\non = false\n")
    table(root, "statuses", "[elsewhere]\non = false\n")
    table(root, "calendar", "")
    said = "\n".join(dates(capsys))
    assert "freez isn't in the day-kinds table" in said
    assert "elsewhere" not in said  # which has nothing to do with dates

    def fails(names):
        raise addons.AddonError("no answer")

    monkeypatch.setattr(addons, "for_session", fails)
    assert "weren't counted: team@m." in dates(capsys)[1]


def test_lunch_that_ends_before_it_starts_is_the_default_one(root):
    (root / "settings.toml").write_text('lunch_starts = "13:30"\n')
    settings = config.load()
    assert "lunch starts at 13:30 and ends at 13:00" in settings.problems[0]
    assert settings.settings["lunch_starts"].value == "12:00"
    assert settings.settings["lunch_starts"].owner == "default"
    (root / "settings.toml").write_text('lunch_starts = "13:30"\nlunch_ends = "14:00"\n')
    assert loaded().settings["lunch_ends"].value == "14:00"


def test_a_kind_from_an_add_on_that_is_off_is_not_a_mistake(root):
    (root / "settings.toml").write_text('addons = ["team@m"]\n')
    table(root, "calendar", "[x]\nkind = 'hack-day'\nstart_date = 2026-03-10\n")
    settings = config.load({})
    assert settings.problems == []
    assert "hack-day" in settings.waiting[0]


# ---- counting ----


@pytest.fixture
def spring(root):
    """A holiday on Friday the 13th, hack days on the 17th and 18th, and a freeze from the
    19th to the 22nd."""
    table(root, "day-kinds", "[hack-day]\ntext = 'Other work.'\ncards = false\n")
    table(
        root,
        "calendar",
        "[spring]\nkind = 'holiday'\nstart_date = 2026-03-13\n"
        "[hack]\nkind = 'hack-day'\nstart_date = 2026-03-17\nend_date = 2026-03-18\n"
        "[quarter]\nkind = 'freeze'\nstart_date = 2026-03-19\nend_date = 2026-03-22\n"
        "[careful]\nkind = 'caution'\nstart_date = 2026-03-23\n"
        "[later]\nkind = 'holiday'\nstart_date = 2026-12-25\n",
    )
    return root


@pytest.mark.parametrize(
    ("start", "count", "limit", "end"),
    [
        (10, 1, "works", 11),
        (10, 3, "works", 16),  # past the holiday and the weekend
        (10, 4, "works", 17),
        (10, 4, "cards", 19),  # and the hack days
        (14, 1, "works", 16),  # from a Saturday
        (16, -1, "works", 12),
        (19, -2, "cards", 12),
    ],
)
def test_adding_days_and_counting_them_agree(spring, start, count, limit, end):
    settings = loaded()
    assert days.add(settings, march(start), count, limit)[-1].date == march(end)
    if count > 0:
        passed = days.through(settings, march(start), march(end))
        assert sum(getattr(day, limit) for day in passed) == count


def test_the_command_says_what_was_left_out(spring, capsys):
    assert dates(capsys, "add", "2026-03-10", "4", "--cards") == [
        "Thu 2026-03-19 (days with card work after Tue 2026-03-10: 4)",
        "- left out: spring, Fri 2026-03-13",
        "- left out: hack, Tue 2026-03-17 to Wed 2026-03-18",
    ]
    assert dates(capsys, "add", "2026-03-16", "-2") == [
        "Wed 2026-03-11 (working days before Mon 2026-03-16: 2)",
        "- left out: spring, Fri 2026-03-13",
    ]
    assert dates(capsys, "count", "2026-03-10", "2026-03-18") == [
        "5 (working days after Tue 2026-03-10, through Wed 2026-03-18)",
        "- left out: spring, Fri 2026-03-13",
    ]
    assert dates(capsys, "count", "2026-03-10", "2026-03-10")[0].startswith("0 ")


def test_the_first_day_to_release_on(spring, capsys):
    assert dates(capsys, "release") == ["Tue 2026-03-10 (the first day to release on)"]
    assert dates(capsys, "release", "2026-03-19") == [
        "Mon 2026-03-23 (the first day to release on)",
        "- left out: quarter, Thu 2026-03-19 to Fri 2026-03-20",
        "Only low-risk changes can go out then; `--risky` is for the rest.",
    ]
    assert dates(capsys, "release", "2026-03-19", "--risky") == [
        "Tue 2026-03-24 (the first day to release on)",
        "- left out: quarter, Thu 2026-03-19 to Fri 2026-03-20",
        "- left out: careful, Mon 2026-03-23",
    ]


def test_a_morning_off_is_not_why_a_day_was_left_out(spring, capsys):
    with (spring / "tables" / "calendar.toml").open("a") as out:
        out.write("[dentist]\nkind = 'time-off'\nstart_date = 2026-03-19\nend_time = '11:00'\n")
    assert "dentist" not in str(dates(capsys, "release", "2026-03-19"))
    with (spring / "tables" / "calendar.toml").open("a") as out:
        out.write("[away]\nkind = 'time-off'\nstart_date = 2026-03-11\nstart_time = '08:00'\n")
    assert dates(capsys, "add", "2026-03-10", "1")[1:] == ["- left out: away, Wed 2026-03-11"]


def test_what_the_command_says_about_a_day(spring, capsys):
    assert dates(capsys) == dates(capsys, "on", "2026-03-10")
    assert dates(capsys) == ["Tue 2026-03-10: a working day, 09:00–17:00, lunch 12:00–13:00."]
    assert dates(capsys, "on", "2026-03-13") == [
        "Fri 2026-03-13: not a working day.",
        "- spring (holiday): A day the whole company is off.",
    ]
    assert dates(capsys, "on", "2026-03-17")[0].endswith("13:00. No card work.")
    assert dates(capsys, "on", "2026-03-19")[0].endswith("13:00. No releases.")
    assert dates(capsys, "on", "2026-03-23")[0].endswith("13:00. Only low-risk releases.")


def test_part_of_a_day_off_says_when(root, capsys):
    table(root, "calendar", f"[x]\n{FULL}end_time = '14:00'\n")
    assert dates(capsys)[:2] == [
        "Tue 2026-03-10: a working day, 14:00–17:00.",  # and lunch is over
        "- x (time-off, until 14:00): The user is off.",
    ]
    table(root, "calendar", f"[x]\n{FULL}start_time = '10:00'\nend_time = '11:00'\n")
    assert dates(capsys)[1].startswith("- x (time-off, from 10:00, until 11:00)")


@pytest.mark.parametrize(
    ("times", "said"),
    [
        ("end_time = '12:00'", "12:00–17:00, lunch 12:00–13:00."),
        ("end_time = '12:30'", "12:30–17:00."),
        ("start_time = '12:30'", "09:00–12:30, lunch 12:00–13:00."),
        ("start_time = '12:00'", "09:00–12:00."),
    ],
)
def test_lunch_is_said_when_they_work_as_it_starts(root, capsys, times, said):
    table(root, "calendar", f"[x]\n{FULL}{times}\n")
    assert dates(capsys)[0] == f"Tue 2026-03-10: a working day, {said}"


def test_dates_are_the_calendars_even_after_midnight(root, capsys, monkeypatch):
    late = datetime.fromisoformat("2026-03-11T00:40:00").astimezone()
    monkeypatch.setattr(clock, "now", lambda: late)
    assert dates(capsys)[0].startswith("Wed 2026-03-11")


def test_holidays_that_may_be_missing_are_said(spring, capsys):
    (last,) = dates(capsys, "add", "2026-12-28", "2")[1:]
    assert last == "The calendar's last holiday is Fri 2026-12-25; later ones may be missing."
    table(
        spring,
        "calendar",
        "[x]\nkind = 'holiday'\nstart_date = 2026-12-24\nend_date = 2027-01-01\n",
    )
    assert "last holiday is Fri 2027-01-01" in dates(capsys, "on", "2027-01-02")[-1]
    assert len(dates(capsys, "on", "2026-12-31")) == 2
    table(spring, "calendar", "")
    assert "no holidays in the calendar" in dates(capsys, "add", "2026-03-10", "2")[1]


def test_a_table_mistake_is_said_beside_the_answer(root, capsys):
    table(root, "calendar", f"[x]\n{FULL}end_date = 2026-03-09\n")
    for args, code in ((["on"], 0), (["add", "2026-03-10", "0"], 1)):
        assert cli.main(["dates", *args]) == code
        assert "x ends before it starts" in capsys.readouterr().err


def test_hours_off_on_a_holiday_are_not_why(spring, capsys):
    with (spring / "tables" / "calendar.toml").open("a") as out:
        out.write("[dentist]\nkind = 'time-off'\nstart_date = 2026-03-13\nend_time = '11:00'\n")
    assert dates(capsys, "add", "2026-03-12", "1")[1:] == ["- left out: spring, Fri 2026-03-13"]


def test_a_late_shift_can_end_early_past_midnight(root):
    table(root, "weekdays", "[tuesday]\nstarts = '18:00'\nends = '02:00'\n")
    table(root, "calendar", f"[x]\n{FULL}start_time = '00:30'\n")
    assert hours(days.on(loaded(), march(10))) == ["18:00-00:30"]


def test_a_holiday_that_is_off_is_not_the_last(spring, capsys):
    with (spring / "tables" / "calendar.toml").open("a") as out:
        out.write("[old]\nkind = 'holiday'\nstart_date = 2027-05-05\non = false\n")
    assert "last holiday is Fri 2026-12-25" in dates(capsys, "on", "2027-01-05")[-1]


def test_the_last_holiday_itself_needs_no_warning(spring, capsys):
    assert len(dates(capsys, "on", "2026-12-25")) == 2
    assert "may be missing" in dates(capsys, "on", "2026-12-26")[-1]


def test_ten_years_is_as_far_as_it_looks(root):
    settings, far = loaded(), march(10) + timedelta(3660)
    assert len(days.through(settings, march(10), far)) == 3660
    with pytest.raises(days.DatesError):
        days.through(settings, march(10), far + timedelta(1))
    assert days.step(settings, march(10), 3660).date == far
    with pytest.raises(days.DatesError):
        days.step(settings, march(10), 3661)


@pytest.mark.parametrize(
    ("args", "problem"),
    [
        (["on", "tuesday"], "'tuesday' isn't a date, such as 2027-01-31"),
        (["on", "0001-01-01"], "no such day"),
        (["on", ""], "'' isn't a date"),  # such as a variable that wasn't set
        (["add", "2026-02-30", "1"], "isn't a date"),
        (["add", "2026-03-10", "0"], "can't be 0"),
        (["add", "2026-03-10", "two"], "'two' isn't a number of days"),
        (["add", "2026-03-10", "99999999999"], "no such day within 10 years"),
        (["add", "9999-12-30", "9"], "no such day after 9999-12-30"),
        (["add", "0001-01-02", "-9"], "no such day after 0001-01-02, or before it"),
        (["count", "2026-03-10", "2026-03-09"], "is before"),
        (["count", "2026-03-10", "2062-03-10"], "more than 10 years apart"),
    ],
)
def test_no_answer_is_said(root, capsys, args, problem):
    assert cli.main(["dates", *args]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert problem in err


def test_a_week_with_no_working_days_gives_up(root, capsys):
    rows = "".join(f"[{day}]\non = false\n" for day in config.WEEKDAYS)
    table(root, "weekdays", rows)
    assert cli.main(["dates", "release"]) == 1
    assert "no such day within 10 years of 2026-03-10" in capsys.readouterr().err


def test_counting_agrees_with_a_plain_count(root):
    """Random calendars, counted here a day at a time from lists of dates."""
    kinds = {"holiday": {"works", "cards", "releases"}, "freeze": {"releases"}, "key-date": set()}
    kinds |= {"time-off": kinds["holiday"], "caution": set()}
    chance = random.Random(7)
    for _ in range(25):
        rows, out = [], {"works": set(), "cards": set(), "releases": set()}
        for n in range(chance.randrange(12)):
            kind = chance.choice(sorted(kinds))
            first = march(1) + timedelta(chance.randrange(90))
            length = chance.randrange(1, 8)
            last = first + timedelta(length - 1)
            rows.append(f"[r{n}]\nkind = '{kind}'\nstart_date = {first}\nend_date = {last}\n")
            for limit in kinds[kind]:
                out[limit] |= {first + timedelta(i) for i in range(length)}
        table(root, "calendar", "".join(rows))
        settings = loaded()
        for limit, ruled_out in out.items():
            start = march(1) + timedelta(chance.randrange(60))
            after = [start + timedelta(n) for n in range(150)]
            good = [day for day in after if day.weekday() < 5 and day not in ruled_out]
            count = chance.randrange(1, 20)
            end = [day for day in good if day > start][count - 1]
            assert days.add(settings, start, count, limit)[-1].date == end
            passed = days.through(settings, start, end)
            assert sum(getattr(day, limit) for day in passed) == count
            if limit == "releases":
                assert days.release(settings, start)[-1].date == good[0]


@pytest.mark.parametrize(
    "args",
    [
        ["add", "2026-03-10"],
        ["count", "2026-03-10"],
        ["on", "2026-03-10", "2026-03-11"],
        ["release", "2026-03-10", "5"],
        ["add", "2026-03-10", "5", "--risky"],
        ["release", "--cards"],
        ["what"],
    ],
)
def test_a_wrong_command_shows_how(root, capsys, args):
    assert cli.main(["dates", *args]) == 2
    assert "worklog dates add DATE N" in capsys.readouterr().err
