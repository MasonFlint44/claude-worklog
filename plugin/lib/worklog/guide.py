"""The text every skill loads first: the ground rules, the user's standards for the skill,
and extra instructions for it.

The rules and instructions are Markdown files; one that's empty counts as absent:

    guides/ground-rules.md    in the data folder, replaces the ground rules
    skills/<skill>.md         in the data folder, adds to one skill
    worklog/skills/<skill>.md in an add-on, adds to one skill, before the user's

An add-on can't replace the ground rules: what's posted in the user's name is theirs to
decide. A team's conventions are standards, which the user can see and turn off.
"""

from __future__ import annotations

import re

from worklog import clock, config, files, paths

RULES = "ground-rules.md"
STANDARDS = """# The user's standards

When a request would break one of these, say so plainly and offer what would meet it. The
user decides.

"""


def text(skill: str = "", settings: config.Config | None = None) -> str:
    """The guide for `skill`, or the ground rules and every standard. Whatever couldn't be
    read is named at the top, never skipped silently."""
    if skill and not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", skill):
        raise ValueError(f"{skill!r} isn't a skill name")
    rules = (paths.PLUGIN_ROOT / "guides" / RULES).read_text(encoding="utf-8").strip()
    settings = settings or config.load()
    problems = list(settings.problems)
    parts = []
    standards = settings.standards(skill)
    if standards:
        parts.append(STANDARDS + "\n".join(f"- {standard}" for standard in standards))
    for owner, folder in settings.layers:
        if owner == "the user":
            rules = files.read(folder / "guides" / RULES, problems).strip() or rules
        extra = files.read(folder / "skills" / f"{skill}.md", problems) if skill else ""
        if extra := extra.strip():
            parts.append(f"# Extra instructions for {skill}, from {owner}\n\n{extra}")

    notices = []
    if problems:
        listed = "\n".join(f"- {problem}" for problem in problems)
        notices = [f"Tell the user about these problems with worklog's settings:\n\n{listed}"]
    now, day_starts = clock.now(), settings.settings["day_starts"].value
    loaded = f"Loaded {now:%A %Y-%m-%d %H:%M %z}."
    if (counts := clock.workday(now, day_starts)) != now.date():
        loaded += f" In the log, plan and wrap, it's still {counts:%A %Y-%m-%d} until {day_starts}."
    return "\n\n".join([*notices, rules, *parts, loaded])
