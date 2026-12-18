"""Add-ons on in this session.

A plugin's folder changes with every update, and Claude Code keeps old folders for a
while, so a folder that exists says nothing about whether an add-on is on. Instead each
add-on's own SessionStart hook records its current folder for the session it starts in:
`<state>/sessions/<session id>/addons/<name>`. One folder per session, because several
sessions can be open at once with different add-ons on. The hook doesn't call worklog,
since one plugin's bin/ isn't on the PATH of another plugin's hooks. Its command, in a
SessionStart hook with no matcher (so it records itself on resume and after compaction):

    [ -n "$CLAUDE_CODE_SESSION_ID" ] &&
    d="${XDG_STATE_HOME:-$HOME/.local/state}/worklog/sessions/$CLAUDE_CODE_SESSION_ID/addons" &&
    mkdir -p "$d" && printf '%s\\n' "$CLAUDE_PLUGIN_ROOT" > "$d/<name>"

tests/fixtures/example-addon/hooks/hooks.json has it as JSON.

Hooks run at once, so worklog's own session-start hook can run before an add-on has
recorded itself; everything after it sees the record.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path

from worklog import paths

KEEP_DAYS = 30  # a session folder untouched this long is removed


def sessions_folder() -> Path:
    return paths.state_folder() / "sessions"


def current_session() -> str | None:
    """This session's id, from Claude Code; None outside Claude Code."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    return session if re.fullmatch(r"[A-Za-z0-9_-]+", session) else None


def last_touched(folder: Path) -> float:
    return max((p.stat().st_mtime for p in folder.rglob("*")), default=folder.stat().st_mtime)


def found(session: str | None = None) -> dict[str, Path]:
    """The add-ons that recorded themselves in this session, by name. Outside Claude Code,
    those of the most recent session that recorded any."""
    session = session or current_session()
    if session:
        folder = sessions_folder() / session / "addons"
    else:
        recorded = [f / "addons" for f in _session_folders() if (f / "addons").is_dir()]
        if not recorded:
            return {}
        folder = max(recorded, key=last_touched)
    if not folder.is_dir():
        return {}
    result = {}
    for entry in folder.iterdir():
        root = Path(entry.read_text().strip())
        if (root / ".claude-plugin" / "plugin.json").is_file():
            result[entry.name] = root
    return result


def prune(now: float | None = None) -> None:
    """Remove the folders of sessions untouched for KEEP_DAYS."""
    cutoff = (now or time.time()) - KEEP_DAYS * 86_400
    for folder in _session_folders():
        if last_touched(folder) < cutoff:
            shutil.rmtree(folder, ignore_errors=True)


def _session_folders() -> list[Path]:
    root = sessions_folder()
    return [f for f in root.iterdir() if f.is_dir()] if root.is_dir() else []
