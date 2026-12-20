"""Keeping the data folder in git: commit what changed, and with a remote, push it.

One sync runs at a time, behind its own lock, so recording never waits for git. A migration
holds the same lock, or a sync could commit a folder that's half migrated. Sessions still open
from before an update rely on that, so it can't change.

When the remote has commits that aren't here, the two are combined without touching the files.
Only if that works are the changes brought in. Nothing is ever forced, and a conflict is left
for the user.

Git runs in the background here, so nothing may wait for an answer: not a password or a
signing passphrase.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from worklog import clock, data, files, paths

STATE = ".sync.json"  # how the last sync went; not committed
LOCAL_WAIT, NETWORK_WAIT = 60, 120  # seconds for one git command
SAID_AFTER = timedelta(days=1)  # being offline for a while is normal

# Git's own variables, as set in its hooks, would point these commands at another repository.
# These few say how to connect and where the user's settings are.
KEPT = ("GIT_SSH", "GIT_SSL", "GIT_PROXY", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM")
# No questions: git's own, ssh's and the credential manager's windows.
QUIET = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "",
    "SSH_ASKPASS_REQUIRE": "never",
    "GCM_INTERACTIVE": "never",
    "LC_ALL": "C",
}
# Settings the user may have for other repositories that would stop this one, leave files out
# or change them. Renames are off because logs look alike, and one isn't another.
SETTINGS = {
    "commit.gpgSign": "false",
    "push.gpgSign": "false",
    "merge.autoStash": "false",
    "merge.renames": "false",
    "core.hooksPath": os.devnull,
    "core.excludesFile": os.devnull,
    "core.attributesFile": os.devnull,
    "core.autocrlf": "false",
    "core.fsmonitor": "false",
}


class SyncError(Exception):
    """The sync couldn't finish; the message says why, for the user. Nothing is lost."""


@dataclass(frozen=True)
class State:
    tried: datetime | None = None
    failing_since: datetime | None = None
    problem: str = ""


def run(root: Path, message: str = "", *, push: bool = False, wait: float = 30) -> str:
    """Commit and, with `push`, push to the remote if there is one. Says what was done."""
    with data.locked(root, wait, data.SYNC_LOCK):
        before, problem = state(root), ""
        try:
            done = commit(root, message)
            if push:
                done += f"; {send(root)}"
            return done
        except (SyncError, data.DataError) as error:
            problem = str(error)
            raise
        finally:
            now = clock.now()
            since = (before.failing_since or now) if problem else None
            row = {"tried": now, "failing_since": since, "problem": problem}
            files.write(root / STATE, json.dumps(row, default=str) + "\n")


def state(root: Path) -> State:
    """How the last sync went. A file that can't be read is the same as none."""
    try:
        row = json.loads((root / STATE).read_text(encoding="utf-8"))
        tried, since = (
            datetime.fromisoformat(row[name]) if row[name] else None
            for name in ("tried", "failing_since")
        )
        if any(moment and moment.tzinfo is None for moment in (tried, since)):
            return State()
        return State(tried, since, str(row["problem"]))
    except (OSError, ValueError, KeyError, TypeError):
        return State()


def due(root: Path, minutes: int) -> bool:
    """Whether the last try was that long ago. One in the future means the clock was changed."""
    tried = state(root).tried
    return tried is None or not timedelta() <= clock.now() - tried < timedelta(minutes=minutes)


def trouble(root: Path) -> str:
    """What to tell the user once syncing has failed for a day."""
    last = state(root)
    if not last.failing_since or clock.now() - last.failing_since < SAID_AFTER:
        return ""
    return f"the log hasn't synced since {last.failing_since:%Y-%m-%d}: {last.problem}"


def commit(root: Path, message: str = "") -> str:
    check(root)
    git(root, "add", "--all")
    changed = git(root, "diff", "--cached", "--name-only", "-z").split("\0")[:-1]
    if not changed:
        return "Nothing to commit"
    parts = sorted({name.split("/")[0] for name in changed})
    git(root, *identity(root), "commit", "--quiet", "-m", message or f"Update {', '.join(parts)}")
    return f"Committed {len(changed)} file{'s' * (len(changed) != 1)}"


def check(root: Path) -> None:
    """Raise unless the folder is a repository of its own, on a branch, with nothing of the
    user's under way."""
    top = ask(root, "rev-parse", "--show-toplevel")
    if top is None:
        if (root / ".git").exists():
            git(root, "rev-parse", "--show-toplevel")  # raises with git's reason
        raise SyncError(f"{root} isn't a git repository")
    if not os.path.samefile(top, root):  # noqa: PTH121 (top is git's text)
        raise SyncError(f"{root} is inside another repository, {top}, and the log can't go there")
    if ask(root, "symbolic-ref", "--quiet", "HEAD") is None:
        raise SyncError(f"{root} isn't on a branch")
    folder = Path(git(root, "rev-parse", "--absolute-git-dir"))
    for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply"):
        if (folder / name).exists():
            raise SyncError(f"a merge, rebase or the like is under way in {root}")


def identity(root: Path) -> list[str]:
    """Git won't commit without a name and an email, and not everyone has set them."""
    names = {"user.name": "worklog", "user.email": "worklog@localhost"}
    missing = [name for name in names if not ask(root, "config", name)]
    return [part for name in missing for part in ("-c", f"{name}={names[name]}")]


def send(root: Path) -> str:
    """Push the branch, bringing in what the remote has first when that's needed."""
    branch = git(root, "symbolic-ref", "--short", "HEAD")
    remote = ask(root, "config", f"branch.{branch}.remote") or "origin"
    if remote not in git(root, "remote").splitlines():
        return "no remote to push to"
    merge = ask(root, "config", f"branch.{branch}.merge") or f"refs/heads/{branch}"
    theirs = f"refs/remotes/{remote}/{merge.removeprefix('refs/heads/')}"
    if ask(root, "rev-parse", "HEAD") in (None, ask(root, "rev-parse", "--verify", theirs)):
        return "nothing to push"
    push = ("push", "--quiet", remote, f"HEAD:{merge}")
    try:
        git(root, *push, wait=NETWORK_WAIT)
        return "pushed"
    except SyncError:
        git(root, "fetch", "--quiet", "--no-tags", remote, wait=NETWORK_WAIT)
        new = ask(root, "rev-parse", "--verify", theirs)
        if new is None or ask(root, "merge-base", "--is-ancestor", new, "HEAD") is not None:
            raise  # the remote has nothing new, so it's something else
    bring_in(root, new, remote)
    git(root, *push, wait=NETWORK_WAIT)
    return f"brought in changes from {remote}, and pushed"


def bring_in(root: Path, theirs: str, remote: str) -> None:
    """Combine the remote's commits with the ones here, or raise with nothing changed."""
    stop = f"{remote} has commits that aren't here, and "
    base = ask(root, "merge-base", "HEAD", theirs)
    if base is None:
        raise SyncError(f"{stop}they have no history in common with this folder")
    if git(root, "diff", "--name-only", base, theirs, "--", paths.FORMAT):
        # Git might combine it cleanly, with old and new formats in one folder.
        raise SyncError(f"{stop}they change {paths.FORMAT}, so they can't be combined safely")
    tree = ask(root, "merge-tree", "--write-tree", "--no-messages", "HEAD", theirs)
    if tree is None:
        why = "they conflict" if can_combine(root) else "combining them needs git 2.38 or newer"
        raise SyncError(f"{stop}{why}; combine them by hand in {root}")
    both = ("-p", "HEAD", "-p", theirs, "-m", f"Bring in changes from {remote}")
    merged = git(root, *identity(root), "commit-tree", tree, *both)
    with data.locked(root):  # so no session is writing to a file as it's replaced
        git(root, "merge", "--quiet", "--ff-only", merged)


def can_combine(root: Path) -> bool:
    return ask(root, "merge-tree", "--write-tree", "HEAD", "HEAD") is not None


def ask(root: Path, *args: str) -> str | None:
    """What git answers, or None when it says no."""
    try:
        return git(root, *args)
    except SyncError:
        return None


def git(root: Path, *args: str, wait: float = LOCAL_WAIT) -> str:
    """Run git in the folder and give what it printed. It gets no terminal, so ssh can't ask
    for anything either, and a process group of its own, so nothing it started is left."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env |= {name: value for name, value in os.environ.items() if name.startswith(KEPT)}
    settings = [part for name, value in SETTINGS.items() for part in ("-c", f"{name}={value}")]
    try:
        process = subprocess.Popen(
            ["git", *settings, *args],
            cwd=root,
            env={**env, **QUIET},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as error:
        raise SyncError(f"couldn't run git ({error})") from error
    try:
        out, problem = process.communicate(timeout=wait)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGTERM)  # git removes its own lock files on this
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
        raise SyncError(f"git {args[0]} took over {wait:g} seconds") from None
    if process.returncode:
        raise SyncError(f"git {args[0]} failed: {reason(problem)}")
    return out.decode("utf-8", "surrogateescape").removesuffix("\n")


def reason(problem: bytes) -> str:
    """The line of git's that says what went wrong, rather than its hints. A password in the
    remote's address is left out, since this is saved and shown."""
    text = re.sub(r"//[^/\s@]+@", "//", problem.decode("utf-8", "replace"))
    lines = [line.strip() for line in text.splitlines()]
    told = [line for line in lines if line.startswith(("fatal:", "error:", "!"))]
    return (told or [line for line in lines if line] or ["it gave no reason"])[0]
