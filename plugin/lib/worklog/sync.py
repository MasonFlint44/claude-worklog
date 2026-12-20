"""Keeping the data folder in git: commit what changed, and with a remote, push it.

One sync runs at a time, behind its own lock, so recording never waits for git. A migration
holds the same lock, or a sync could commit a folder that's half migrated. Sessions still open
from before an update rely on that, so it can't change.

When the remote has commits that aren't here, they're brought in if no file was changed on both
sides. Files are taken whole: git merging lines, or taking one log for another that was renamed,
could put an entry where it doesn't belong. Nothing is ever forced; the rest is for the user.

Git runs in the background here, so nothing may wait for an answer: not a password or a
signing passphrase.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from worklog import clock, data, files, paths

STATE = ".sync.json"  # how the last sync went; not committed
HINTS = ("hint:", "To ", "Please make sure you have", "and the repository exists")
LOCAL_WAIT, NETWORK_WAIT = 60, 120  # seconds for one git command
SAID_AFTER = timedelta(days=1)  # being offline for a while is normal

# Git's own variables, as set in its hooks, would point these commands at another repository.
# These few say how to connect and where the user's settings are.
KEPT = (
    "GIT_SSH",
    "GIT_SSL",
    "GIT_PROXY",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_NOSYSTEM",
)
# No questions: git's own, ssh's and the credential manager's windows.
QUIET = {
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ASKPASS": "",
    "SSH_ASKPASS_REQUIRE": "never",
    "GCM_INTERACTIVE": "never",
    "LC_ALL": "C",
}
# Settings the user may have for other repositories that would stop this one, leave files out
# or change them. The ignore list is worklog's own, since the folder's may not have its names.
SETTINGS = {
    "commit.gpgSign": "false",
    "push.gpgSign": "false",
    "merge.autoStash": "false",
    "merge.verifySignatures": "false",
    "core.hooksPath": os.devnull,
    "core.excludesFile": str(data.GITIGNORE),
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
    pushing: bool = False  # it was the push that failed


def run(root: Path, message: str = "", *, push: bool = False, wait: float = 30) -> str:
    """Commit and, with `push`, push to the remote if there is one. Says what was done."""
    with data.locked(root, wait, data.SYNC_LOCK) as lock:
        before, pushing = state(root), False
        try:
            done = commit(root, message)
            if push:
                pushing = True
                done += f"; {send(root, lock)}"
        except (SyncError, data.DataError) as error:
            now = clock.now()
            save(root, State(now, before.failing_since or now, str(error), pushing))
            raise
        # A push that failed still has, until one works.
        still = before.pushing and not push
        save(root, replace(before, tried=clock.now()) if still else State(clock.now()))
        return done


def save(root: Path, state: State) -> None:
    files.write(root / STATE, json.dumps(asdict(state), default=str) + "\n")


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
        return State(tried, since, str(row["problem"]), bool(row["pushing"]))
    except (OSError, ValueError, KeyError, TypeError):
        return State()


def due(root: Path, minutes: int) -> bool:
    """Whether the last try was that long ago. One in the future means the clock was changed."""
    tried = state(root).tried
    return tried is None or not 0 <= (clock.now() - tried).total_seconds() < minutes * 60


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
    message = message or f"Update {', '.join(parts)}"
    git(root, "commit", "--quiet", "-m", message, settings=identity(root))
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


def identity(root: Path) -> dict[str, str]:
    """Git won't commit without a name and an email, and not everyone has set them."""
    names = {"user.name": "worklog", "user.email": "worklog@localhost"}
    return {name: value for name, value in names.items() if not ask(root, "config", name)}


def send(root: Path, lock: int) -> str:
    """Push the branch, bringing in what the remote has first when that's needed. The commit
    is looked up once, so one the user makes meanwhile is left for the next sync."""
    branch = git(root, "symbolic-ref", "--short", "HEAD")
    remote = ask(root, "config", f"branch.{branch}.remote") or "origin"
    if remote not in git(root, "remote").splitlines():
        return "no remote to push to"
    merge = ask(root, "config", f"branch.{branch}.merge") or f"refs/heads/{branch}"
    ours = ask(root, "rev-parse", "--verify", "HEAD")
    last = ask(root, "rev-parse", "--verify", tracked(remote, merge))
    if ours in (None, last):
        return "nothing to push"
    try:
        git(root, "push", "--quiet", remote, f"{ours}:{merge}", wait=NETWORK_WAIT)
        return "pushed"
    except SyncError:
        theirs = fetched(root, remote, merge)
        if theirs is None or is_ancestor(root, theirs, ours):
            raise  # the remote has nothing new, or can't be reached
    if last and not is_ancestor(root, last, theirs):
        raise SyncError(f"the history on {remote} was rewritten, so nothing was pushed to it")
    ours = bring_in(root, ours, theirs, remote, lock)
    git(root, "push", "--quiet", remote, f"{ours}:{merge}", wait=NETWORK_WAIT)
    return f"brought in changes from {remote}, and pushed"


def tracked(remote: str, merge: str) -> str:
    return f"refs/remotes/{remote}/{merge.removeprefix('refs/heads/')}"


def fetched(root: Path, remote: str, merge: str) -> str | None:
    """The remote's commit. It's kept under a name of worklog's own, so the usual one still
    says what was there last time."""
    kept = "refs/worklog/theirs"
    fetch = ("fetch", "--quiet", "--no-tags", "--refmap=", remote, f"+{merge}:{kept}")
    try:
        git(root, *fetch, wait=NETWORK_WAIT)
    except SyncError:
        return None
    return ask(root, "rev-parse", "--verify", kept)


def is_ancestor(root: Path, old: str, new: str) -> bool:
    return ask(root, "merge-base", "--is-ancestor", old, new) is not None


def bring_in(root: Path, ours: str, theirs: str, remote: str, lock: int) -> str:
    """Combine the remote's commits with the ones here and give the new commit, or raise with
    nothing changed."""
    stop = f"{remote} has commits that aren't here, and "
    base = ask(root, "merge-base", ours, theirs)
    if base is None:
        raise SyncError(f"{stop}they have no history in common with this folder")
    changed = ("diff", "--name-only", base)
    if any(git(root, *changed, side, "--", paths.FORMAT) for side in (ours, theirs)):
        # One side was migrated, so the other's files are in an older format.
        raise SyncError(f"{stop}{paths.FORMAT} has changed, so they can't be combined safely")
    with tempfile.TemporaryDirectory() as folder:  # an index of its own; no file is touched
        index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        git(root, "read-tree", "-i", "-m", "--aggressive", base, ours, theirs, env=index)
        both = git(root, "diff", "--name-only", "--diff-filter=U", "--cached", "-z", env=index)
        if both:
            names = ", ".join(sorted(set(both.split("\0")[:-1])))
            raise SyncError(f"{stop}both sides changed {names}; combine them by hand in {root}")
        tree = git(root, "write-tree", env=index)
    said = ("-p", ours, "-p", theirs, "-m", f"Bring in changes from {remote}")
    merged = git(root, "commit-tree", tree, *said, settings=identity(root))
    # The short lock, so no session is writing to a file as it's replaced. Git has both locks
    # too, in case this process is killed. A cleanup it started would keep them, so none is.
    with data.locked(root) as short:
        merge = ("merge", "--quiet", "--ff-only", "--no-overwrite-ignore", merged)
        no_cleanup = {"gc.auto": "0", "maintenance.auto": "false"}
        git(root, *merge, settings=no_cleanup, keep=(lock, short))
    return merged


def ask(root: Path, *args: str) -> str | None:
    """What git answers, or None when it says no."""
    try:
        return git(root, *args)
    except SyncError:
        return None


def git(
    root: Path,
    *args: str,
    wait: float = LOCAL_WAIT,
    env: dict[str, str] | None = None,
    settings: dict[str, str] | None = None,
    keep: tuple[int, ...] = (),
) -> str:
    """Run git in the folder and give what it printed. It gets no terminal, so ssh can't ask
    for anything either, and a process group of its own, so nothing it started is left when
    it's stopped. `keep` is the handles of locks it holds as well."""
    kept = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("GIT_") or name.startswith(KEPT)
    }
    given = {**SETTINGS, **(settings or {})}.items()
    options = [part for name, value in given for part in ("-c", f"{name}={value}")]
    # Files and not pipes, which a process that git left behind could keep open.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as problem:
        try:
            process = subprocess.Popen(
                ["git", *options, *args],
                cwd=root,
                env={**kept, **QUIET, **(env or {})},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=problem,
                start_new_session=True,
                pass_fds=keep,
            )
        except OSError as error:
            raise SyncError(f"couldn't run git ({error})") from error
        with stopped_after(process):
            try:
                process.wait(wait)
            except subprocess.TimeoutExpired:
                raise SyncError(f"git {args[0]} took over {wait:g} seconds") from None
        out.seek(0)
        problem.seek(0)
        if process.returncode:
            raise SyncError(f"git {args[0]} failed: {reason(problem.read())}")
        return out.read().decode("utf-8", "surrogateescape").removesuffix("\n")


@contextmanager
def stopped_after(process: subprocess.Popen[bytes]) -> Iterator[None]:
    """Stop git and what it started if this is interrupted, by Ctrl-C or a signal included:
    the locks are about to be let go."""
    try:
        yield
    except BaseException:
        for how in (signal.SIGTERM, signal.SIGKILL):  # on the first, git removes its lock files
            try:
                os.killpg(process.pid, how)
                process.wait(5)
            except (ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
                continue
        raise


def reason(problem: bytes) -> str:
    """What git said went wrong, without its hints. A password in the remote's address is left
    out, since this is saved and shown."""
    text = re.sub(r"//[^\s'\"]*@", "//", problem.decode("utf-8", "replace"))
    lines = [line.strip() for line in text.splitlines()]
    told = [line for line in lines if line and not line.startswith(HINTS)]
    return "; ".join(told)[:300] or "it gave no reason"
