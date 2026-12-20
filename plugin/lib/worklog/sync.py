"""Keeping the data folder in git: commit what changed, and with a remote, push it.

One sync runs at a time, behind its own lock, so recording never waits for git. A migration
holds the same lock, or a sync could commit a folder that's half migrated. Sessions still open
from before an update rely on that, so it can't change.

The remote is looked at first. When it has commits that aren't here, they're brought in if no
file was changed on both sides. Files are taken whole: git merging lines, or taking one log for
another that was renamed, could put an entry where it doesn't belong. Nothing is ever forced;
the rest is for the user.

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
from urllib.parse import quote

from worklog import clock, data, files, paths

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
    if git(root, "ls-files", "--unmerged"):  # a stash leaves no other sign
        raise SyncError(f"there are conflicts to settle in {root}")


def identity(root: Path) -> dict[str, str]:
    """Git won't commit without a name and an email, and not everyone has set them."""
    names = {"user.name": "worklog", "user.email": "worklog@localhost"}
    return {name: value for name, value in names.items() if not ask(root, "config", name)}


def send(root: Path, lock: int) -> str:
    """Bring in what the remote has, and push what's here. The commit here is looked up once,
    so one the user makes meanwhile is left for the next sync."""
    head = git(root, "symbolic-ref", "HEAD")
    branch = head.removeprefix("refs/heads/")
    remote = remote_for(root, branch)
    if remote is None:
        return "no remote to push to"
    merge = ask(root, "config", f"branch.{branch}.merge") or head
    usual = f"refs/remotes/{remote}/{merge.removeprefix('refs/heads/')}"  # git's name for it
    record = f"refs/worklog/last/{quote(branch, safe='')}"  # what both had after a sync
    ours = git(root, "rev-parse", "--verify", "HEAD")
    try:
        theirs = git(root, "ls-remote", remote, merge, wait=NETWORK_WAIT).partition("\t")[0]
    except SyncError:
        if ours != ask(root, "rev-parse", "--verify", usual):
            raise
        return f"nothing to push, and couldn't reach {remote}"
    done = []
    if theirs and ours != theirs:
        if ask(root, "cat-file", "-e", theirs) is None:  # it isn't here yet
            fetch = ("fetch", "--quiet", "--no-tags", remote, f"+{merge}:{usual}")
            git(root, *fetch, wait=NETWORK_WAIT)
            theirs = git(root, "rev-parse", "--verify", usual)
        check_history(root, ours, theirs, shared(root, ours, head, usual, record), remote)
        if not is_ancestor(root, theirs, ours):
            ours = bring_in(root, ours, theirs, remote, lock)
            done.append(f"brought in changes from {remote}")
    if ours != theirs:
        # Only if the remote is still as it was. It's never forced: ours has all of theirs.
        lease = f"--force-with-lease={merge}:{theirs}"
        git(root, "push", "--quiet", lease, remote, f"{ours}:{merge}", wait=NETWORK_WAIT)
        done.append("pushed")
    git(root, "update-ref", record, ours)
    return " and ".join(done) or "nothing to push"


def remote_for(root: Path, branch: str) -> str | None:
    """The branch's own remote, else origin, else the only one there is."""
    remotes = git(root, "remote").splitlines()
    for name in (ask(root, "config", f"branch.{branch}.remote"), "origin"):
        if name in remotes:
            return name
    if len(remotes) > 1:
        raise SyncError(f"{branch} has no remote set, and there's a choice: {', '.join(remotes)}")
    return remotes[0] if remotes else None


def shared(root: Path, ours: str, head: str, usual: str, record: str) -> list[str]:
    """Commits that this branch and the remote's have both had: where the remote's has been, by
    git's own log, if this one has been there too, since the user may have pushed by hand; and
    after the last sync, since the log is wiped when a password is taken out thoroughly."""
    past = ("log", "--walk-reflogs", "--format=%H")
    here = set((ask(root, *past, head, "--") or "").split())
    there = (ask(root, *past, "--max-count=20", usual, "--") or "").split()
    both = [commit for commit in there if commit in here or is_ancestor(root, commit, ours)]
    return list(dict.fromkeys(filter(None, [ask(root, "rev-parse", "--verify", record), *both])))


def check_history(root: Path, ours: str, theirs: str, shared: list[str], remote: str) -> None:
    """Raise if the two can't be brought together: they never were one, or a commit both had
    was taken out of one, to remove a password, say. The other side would bring it back."""
    if ask(root, "merge-base", ours, theirs) is None:
        raise SyncError(
            f"{remote} has commits with no history in common with this folder; to keep both, run"
            f" `git pull --no-rebase --allow-unrelated-histories {remote} <branch>` in {root}"
        )
    for commit in shared:
        if is_ancestor(root, commit, ours) != is_ancestor(root, commit, theirs):
            raise SyncError(
                f"commits that both {root} and {remote} had were taken out of one of them, and"
                " syncing would bring them back; take them out of the other too, by hand"
            )


def is_ancestor(root: Path, old: str, new: str) -> bool:
    return ask(root, "merge-base", "--is-ancestor", old, new) is not None


def bring_in(root: Path, ours: str, theirs: str, remote: str, lock: int) -> str:
    """Combine the remote's commits with the ones here and give the new commit, or raise with
    nothing changed."""
    stop = f"{remote} has commits that aren't here, and "
    base = git(root, "merge-base", ours, theirs)
    changed = ("diff", "--name-only", base)
    if any(git(root, *changed, side, "--", paths.FORMAT) for side in (ours, theirs)):
        # One side was migrated, so the other's files are in an older format.
        raise SyncError(f"{stop}{paths.FORMAT} has changed, so they can't be combined safely")
    merged = theirs if base == ours else combine(root, base, ours, theirs, remote, stop)
    # The short lock, so no session is writing to a file as it's replaced. Git has both locks
    # too, and goes on to the end if this process is stopped. A cleanup it started would keep
    # them, so none is.
    with data.locked(root) as short:
        merge = ("merge", "--quiet", "--ff-only", "--no-overwrite-ignore", merged)
        no_cleanup = {"gc.auto": "0", "maintenance.auto": "false"}
        git(root, *merge, settings=no_cleanup, keep=(lock, short))
    return merged


def combine(root: Path, base: str, ours: str, theirs: str, remote: str, stop: str) -> str:
    """A commit with the files each side changed, or raise if one was changed on both."""
    with tempfile.TemporaryDirectory() as folder:  # an index of its own; no file is touched
        index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
        git(root, "read-tree", "-i", "-m", "--aggressive", base, ours, theirs, env=index)
        both = git(root, "diff", "--name-only", "--diff-filter=U", "--cached", "-z", env=index)
        if both:
            names = ", ".join(sorted(set(both.split("\0")[:-1])))
            names = names.encode("utf-8", "backslashreplace").decode()  # so it can be shown
            raise SyncError(f"{stop}both sides changed {names}; combine them by hand in {root}")
        tree = git(root, "write-tree", env=index)
    said = ("-p", ours, "-p", theirs, "-m", f"Bring in changes from {remote}")
    return git(root, "commit-tree", tree, *said, settings=identity(root))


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
    it's stopped. With `keep`, the handles of locks it's to hold as well, it isn't stopped but
    left to finish."""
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
                    env={**kept, **QUIET, **(env or {})},
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=problem,
                    start_new_session=True,
                    pass_fds=keep,
                )
            process.wait(wait)
        except OSError as error:
            raise SyncError(f"couldn't run git ({error})") from error
        except subprocess.TimeoutExpired:
            raise SyncError(f"git {args[0]} took over {wait:g} seconds") from None
        finally:
            if process and process.returncode is None and not keep:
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
