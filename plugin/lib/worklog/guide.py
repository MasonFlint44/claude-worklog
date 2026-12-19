"""The text every skill loads first: the ground rules, and extra instructions for the skill.

Both can be customized with Markdown files; one that's empty counts as absent:

    guides/ground-rules.md    in the data folder, replaces the ground rules
    skills/<skill>.md         in the data folder, adds to one skill
    worklog/skills/<skill>.md in an add-on, adds to one skill, before the user's

An add-on can't replace the ground rules: what's posted in the user's name is theirs to
decide. A team's conventions are standards, which the user can see and turn off.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from worklog import paths

RULES = "ground-rules.md"


def text(skill: str = "", addons: dict[str, Path] | None = None) -> str:
    """The guide for `skill`, or the ground rules alone. `addons` is in settings' order.
    A file or data folder that can't be read is named at the top, never skipped silently."""
    if skill and not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", skill):
        raise ValueError(f"{skill!r} isn't a skill name")
    problems: list[str] = []
    rules = (paths.PLUGIN_ROOT / "guides" / RULES).read_text(encoding="utf-8").strip()
    layers = [(f"the {name} add-on", root / "worklog") for name, root in (addons or {}).items()]
    data = paths.data_folder()
    if data:
        rules = read(data / "guides" / RULES, problems) or rules
        layers.append(("the user", data))
    elif os.environ.get("WORKLOG_HOME"):
        problems.append(f"the user's data folder ({paths.data_folder_problem()})")

    extras = []
    for owner, folder in layers:
        extra = read(folder / "skills" / f"{skill}.md", problems) if skill else ""
        if extra:
            extras.append(f"# Extra instructions for {skill}, from {owner}\n\n{extra}")

    loaded = f"Loaded {datetime.now().astimezone():%A %Y-%m-%d %H:%M %z}."
    notices = [f"worklog couldn't read {problem}. Tell the user." for problem in problems]
    return "\n\n".join([*notices, rules, *extras, loaded])


def read(path: Path, problems: list[str]) -> str:
    """The file's text, "" when there's none."""
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return ""
    except OSError as error:
        problems.append(f"{path} ({error.strerror})")
        return ""
    except UnicodeDecodeError:
        problems.append(f"{path} (it isn't UTF-8 text)")
        return ""
