"""Add-ons, as Claude Code reports them.

`claude plugin list --json` gives every installed plugin with its current folder and
whether it's on (`enabled`) for the folder it runs in, project settings included. That
covers an add-on updated (a new folder), uninstalled (gone), or turned off for everywhere
or for one project, with nothing for the add-on to do. It takes about a second, so worklog
asks only when settings list add-ons.

The list applies a project's plugin settings only when run from the project's top
folder, so it's run from $CLAUDE_PROJECT_DIR when that's set. Hooks get that and Claude's
commands don't, so the session-start hook asks once and passes the answer to the session's
commands in $WORKLOG_ADDONS, which also saves them the wait. There's no shared copy, since
an add-on can be on in one session's project and off in another's.

Settings name an add-on by its full id, plugin@marketplace, because two marketplaces can
each have a plugin of the same name. Plugins loaded for one session with `--plugin-dir`
aren't in the list.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path

TIMEOUT = 5  # seconds; hooks get 10, and the call takes under one
PASSED = "WORKLOG_ADDONS"


class AddonError(Exception):
    """Claude Code couldn't be asked, so which add-ons are on isn't known."""


def enabled_plugins(cwd: Path | None = None) -> dict[str, Path]:
    """Every plugin on for `cwd`, by id (plugin@marketplace), with its folder."""
    if cwd is None and os.environ.get("CLAUDE_PROJECT_DIR"):
        cwd = Path(os.environ["CLAUDE_PROJECT_DIR"])
    claude = shutil.which("claude")
    if not claude:
        raise AddonError("the claude command isn't on PATH")
    try:
        result = subprocess.run(
            [claude, "plugin", "list", "--json"],
            cwd=cwd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired as error:
        raise AddonError(f"claude plugin list took over {TIMEOUT} seconds") from error
    except OSError as error:
        raise AddonError(f"claude plugin list couldn't run ({error})") from error
    if result.returncode:
        raise AddonError(f"claude plugin list failed: {result.stderr.strip()[-300:]}")
    try:
        plugins = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AddonError(f"claude plugin list gave no JSON ({error})") from error
    # Another tool's output: check its shape rather than trust it, so a renamed field
    # reads as "couldn't check", not as every add-on turned off.
    if not isinstance(plugins, list) or not all(isinstance(p, dict) for p in plugins):
        raise AddonError("claude plugin list gave output of an unexpected shape")
    enabled = {}
    for plugin in plugins:
        plugin_id, on = plugin.get("id"), plugin.get("enabled")
        if not isinstance(plugin_id, str) or not isinstance(on, bool):
            raise AddonError(f"claude plugin list gave an entry without id or enabled: {plugin}")
        if not on:
            continue
        folder = plugin.get("installPath")
        if folder is None and plugin_id.endswith("@builtin"):
            continue  # built into Claude Code, with no folder; never an add-on
        if not isinstance(folder, str) or not folder:
            raise AddonError(f"claude plugin list gave {plugin_id} no folder")
        enabled[plugin_id] = Path(folder)
    return enabled


def found(names: list[str], cwd: Path | None = None) -> dict[str, Path]:
    """The add-ons named (by settings) that are on, with their folders. Asks Claude Code
    only when there are names to look for."""
    if not names:
        return {}
    for name in names:
        if not all(name.partition("@")):
            raise AddonError(f"{name!r} in settings isn't plugin@marketplace")
    plugins = enabled_plugins(cwd)
    return {name: plugins[name] for name in names if name in plugins}


def for_session(names: list[str]) -> dict[str, Path]:
    """What `found` gives, from the session-start hook's answer when it still holds: the
    same names, and folders that are still there."""
    try:
        passed = json.loads(os.environ.get(PASSED, ""))
        folders = {name: Path(folder) for name, folder in passed["found"].items()}
        if passed["names"] == names and all(folder.is_dir() for folder in folders.values()):
            return folders
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        pass  # not passed, or not by this version: ask
    return found(names)


def pass_to_session(names: list[str]) -> None:
    """From the session-start hook: look the add-ons up and leave the answer for the
    session's commands, through the file Claude Code reads their environment from."""
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not names or not env_file:
        return
    folders = {name: str(folder) for name, folder in found(names).items()}
    answer = json.dumps({"names": names, "found": folders})
    with Path(env_file).open("a", encoding="utf-8") as out:
        out.write(f"export {PASSED}={shlex.quote(answer)}\n")
