"""Keeping the data folder in git: commit what changed, and with a remote, push it.

One sync runs at a time, behind its own lock, so recording never waits for git. A migration
holds the same lock, or a sync could commit a folder that's half migrated. Sessions still open
from before an update rely on that, so it can't change.

It only ever adds to the remote. When the remote has commits that aren't here, or no longer has
ones it had, the rest is for the user: git merging two versions of a log could put an entry
where it doesn't belong.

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
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from worklog import clock, data, files

STATE = ".sync.json"  # how the last sync went; not committed
STOPS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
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
    with data.locked(root, wait, data.SYNC_LOCK):
        before, pushing = state(root), False
        try:
            done = commit(root, message)
            if push:
                pushing = True
                done += f"; {send(root)}"
        except SyncError as error:
            now = clock.now()
            save(
                root, State(now, before.failing_since or now, str(error), pushing or before.pushing)
            )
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
    if git(root, "ls-files", "--unmerged"):  # a stash leaves no other sign
        raise SyncError(f"there are conflicts to settle in {root}")


def identity(root: Path) -> dict[str, str]:
    """Git won't commit without a name and an email, and not everyone has set them."""
    names = {"user.name": "worklog", "user.email": "worklog@localhost"}
    return {name: value for name, value in names.items() if not ask(root, "config", name)}


def send(root: Path) -> str:
    """Push what's here, if that only adds to the remote. The commit here is looked up once, so
    one the user makes meanwhile is left for the next sync."""
    head = git(root, "symbolic-ref", "HEAD")
    branch = head.removeprefix("refs/heads/")
    remote = remote_for(root, branch)
    if remote is None:
        return "no remote to push to"
    own = ask(root, "config", f"branch.{branch}.remote") == remote
    merge = (own and ask(root, "config", f"branch.{branch}.merge")) or head
    usual = f"refs/remotes/{remote}/{merge.removeprefix('refs/heads/')}"  # git's name for it
    ours = git(root, "rev-parse", "--verify", "HEAD")
    try:
        theirs = git(root, "ls-remote", remote, merge, wait=NETWORK_WAIT).partition("\t")[0]
    except SyncError:
        if ours != ask(root, "rev-parse", "--verify", usual):
            raise
        return f"nothing to push, and couldn't reach {remote}"
    if ours == theirs:
        return "nothing to push"
    if theirs:
        check_remote(root, ours, theirs, usual, remote, f"{head}:{merge}")
    # Only if the remote is still as it was. It's never forced: ours has all of theirs.
    lease = f"--force-with-lease={merge}:{theirs}"
    git(root, "push", "--quiet", lease, remote, f"{ours}:{merge}", wait=NETWORK_WAIT)
    return "pushed"


def check_remote(root: Path, ours: str, theirs: str, usual: str, remote: str, refs: str) -> None:
    """Raise unless pushing would only add to the remote, and nothing it once had."""
    if ask(root, "merge-base", "--is-ancestor", theirs, ours) is None:
        name = refs.partition(":")[2].removeprefix("refs/heads/")
        raise SyncError(
            f"{remote} has commits that aren't here. To bring them in, run `git pull --no-rebase"
            f" --allow-unrelated-histories {remote} {name}` in {root}. If they were taken out here"
            " on purpose, force-push by hand instead"
        )
    adds = ("rev-list", "--count", "--ignore-missing", ours, f"^{theirs}")
    if git(root, *adds) != git(root, *adds, *(f"^{commit}" for commit in had(root, usual))):
        raise SyncError(
            f"{remote} no longer has commits it had, and pushing would bring them back. If they"
            f" were taken out on purpose, take them out in {root} too. If not, run"
            f" `git push {remote} {refs}` there"
        )


def had(root: Path, usual: str) -> set[str]:
    """Commits the remote's branch has been at, by git's own log of it. The log starts with the
    first change, so what a clone came with is only in the entry's old value."""
    log = (ask(root, "log", "--walk-reflogs", "--format=%H", usual, "--") or "").split()
    names = (usual, f"{usual}@{{{len(log)}}}")
    return {*log, *filter(None, (ask(root, "rev-parse", "--verify", name) for name in names))}


def remote_for(root: Path, branch: str) -> str | None:
    """The branch's own remote, else origin, else the only one there is."""
    remotes = git(root, "remote").splitlines()
    for name in (ask(root, "config", f"branch.{branch}.remote"), "origin"):
        if name in remotes:
            return name
    if len(remotes) > 1:
        raise SyncError(f"{branch} has no remote set, and there's a choice: {', '.join(remotes)}")
    return remotes[0] if remotes else None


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
    settings: dict[str, str] | None = None,
) -> str:
    """Run git in the folder and give what it printed. It gets no terminal, so ssh can't ask
    for anything either, and a process group of its own, so nothing it started is left when
    it's stopped."""
    kept = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("GIT_") or name.startswith(KEPT)
    }
    given = {**SETTINGS, **(settings or {})}.items()
    options = [part for name, value in given for part in ("-c", f"{name}={value}")]
    # Files and not pipes, which a process that git left behind could keep open.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as problem:
        process = None
        try:
            with signals_held():  # or one could come before there's a process to stop
                process = subprocess.Popen(
                    ["git", *options, *args],
                    cwd=root,
                    env={**kept, **QUIET},
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=problem,
                    start_new_session=True,
                )
            process.wait(wait)
        except OSError as error:
            raise SyncError(f"couldn't run git ({error})") from error
        except subprocess.TimeoutExpired:
            raise SyncError(f"git {args[0]} took over {wait:g} seconds") from None
        finally:
            if process and process.returncode is None:
                stop(process)
        out.seek(0)
        problem.seek(0)
        if process.returncode:
            raise SyncError(f"git {args[0]} failed: {reason(problem.read())}")
        return out.read().decode("utf-8", "surrogateescape").removesuffix("\n")


@contextmanager
def signals_held() -> Iterator[None]:
    """Let a signal that would stop this wait until the end. One that's ignored, as under
    nohup, stays ignored. Only the main thread gets signals."""
    came: list[int] = []
    before = {}
    if threading.current_thread() is threading.main_thread():
        for number in STOPS:
            if signal.getsignal(number) not in (signal.SIG_IGN, None):
                before[number] = signal.signal(number, lambda which, _: came.append(which))
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
        for number in came:
            signal.raise_signal(number)


def stop(process: subprocess.Popen[bytes]) -> None:
    """Stop git and what it started, since the locks are about to be let go."""
    for how in (signal.SIGTERM, signal.SIGKILL):  # on the first, git removes its lock files
        try:
            os.killpg(process.pid, how)
            process.wait(5)
        except (ProcessLookupError, PermissionError, subprocess.TimeoutExpired):
            continue


def reason(problem: bytes) -> str:
    """What git said went wrong, without its hints. A password in the remote's address is left
    out, since this is saved and shown."""
    text = re.sub(r"//[^\s'\"]*@", "//", problem.decode("utf-8", "replace"))
    lines = [line.strip() for line in text.splitlines()]
    told = [line for line in lines if line and not line.startswith(HINTS)]
    return "; ".join(told)[:300] or "it gave no reason"
