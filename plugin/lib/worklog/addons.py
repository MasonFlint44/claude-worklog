"""Add-ons, as Claude Code reports them.

`claude plugin list --json` gives every installed plugin with its current folder and
whether it's on (`enabled`) for the folder it runs in, project settings included. That
covers an add-on updated (a new folder), uninstalled (gone), or turned off for everywhere
or for one project, with nothing for the add-on to do. It takes about a second, so worklog
asks only when settings list add-ons.

Plugins loaded for one session with `--plugin-dir` aren't in the list.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


class AddonError(Exception):
    """Claude Code couldn't be asked, so which add-ons are on isn't known."""


def enabled_plugins(cwd: Path | None = None) -> dict[str, Path]:
    """Every plugin on for `cwd`, by name (its id without `@marketplace`), with its folder."""
    claude = shutil.which("claude")
    if not claude:
        raise AddonError("the claude command isn't on PATH")
    try:
        result = subprocess.run(
            [claude, "plugin", "list", "--json"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired as error:
        raise AddonError("claude plugin list took over 30 seconds") from error
    if result.returncode:
        raise AddonError(f"claude plugin list failed: {result.stderr.strip()[-300:]}")
    try:
        plugins = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise AddonError(f"claude plugin list gave no JSON ({error})") from error
    return {
        plugin["id"].split("@", 1)[0]: Path(plugin["installPath"])
        for plugin in plugins
        if plugin.get("enabled") is True and plugin.get("installPath")
    }


def found(names: list[str], cwd: Path | None = None) -> dict[str, Path]:
    """The add-ons named (by settings) that are on, with their folders. Asks Claude Code
    only when there are names to look for."""
    if not names:
        return {}
    plugins = enabled_plugins(cwd)
    return {name: plugins[name] for name in names if name in plugins}
