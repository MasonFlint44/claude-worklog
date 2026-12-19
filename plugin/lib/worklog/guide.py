"""The text every skill loads first: the ground rules, and extra instructions for the skill.

Each piece is a Markdown file, looked for in the plugin, each add-on and the data folder:

    guides/ground-rules.md    replaces the ground rules; the last layer that has one wins
    skills/<skill>.md         adds to one skill; every layer's is included

In an add-on they sit under its worklog/ folder. A file that's empty counts as absent.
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
    layers = [(f"the {name} add-on", root / "worklog") for name, root in (addons or {}).items()]
    data = paths.data_folder()
    if data:
        layers.append(("the user", data))
    elif os.environ.get("WORKLOG_HOME"):
        problems.append(f"the user's data folder ({paths.data_folder_problem()})")

    rules = (paths.PLUGIN_ROOT / "guides" / RULES).read_text(encoding="utf-8").strip()
    extras = []
    for owner, folder in layers:
        rules = read(folder / "guides" / RULES, problems) or rules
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
