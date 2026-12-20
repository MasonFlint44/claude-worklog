"""Syncing the data folder: what's committed and pushed, what's brought in, and what stops it.
All with real git repositories."""

import http.server
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from worklog import cli, clock, data, entries, paths, sync


@pytest.fixture
def home(tmp_path, monkeypatch):
    """No git settings but the test's, and none of the variables git sets."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return tmp_path


@pytest.fixture
def root(home, monkeypatch):
    data.create(home / "log")
    git(home / "log", "init", "-q", "-b", "main")
    monkeypatch.setenv("WORKLOG_HOME", str(home / "log"))
    return home / "log"


@pytest.fixture
def remote(home, root):
    """A remote with the first sync pushed."""
    git(home, "init", "-q", "--bare", "-b", "main", "remote.git")
    git(root, "remote", "add", "origin", str(home / "remote.git"))
    sync.run(root, push=True)
    return home / "remote.git"


def git(folder, *args):
    made = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, check=True)
    return made.stdout.strip()


def elsewhere(remote, change, message="Elsewhere"):
    """A commit pushed from another clone."""
    other = remote.parent / "other"
    if not other.exists():
        git(remote.parent, "clone", "-q", str(remote), "other")
        git(other, "config", "user.name", "Robin")
        git(other, "config", "user.email", "robin@example.com")
    git(other, "pull", "-q")
    change(other)
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", message)
    git(other, "push", "-q")


def write(name, text):
    def change(folder):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)

    return change


def add(root, session="s1"):
    entries.add(root, session, "typed", "/work", datetime.fromisoformat("2026-03-10T10:00-05:00"))


# ---- committing ----


def test_what_changed_is_committed_but_not_the_locks(root):
    add(root)
    (root / ".DS_Store").write_text("x")
    assert sync.run(root) == "Committed 4 files"
    names = git(root, "ls-files").splitlines()
    assert names == [
        ".gitignore",
        "entries/2026-03-10/s1.jsonl",
        "format.json",
        "recording.toml",
    ]
    assert git(root, "status", "--porcelain") == ""
    assert git(root, "log", "--format=%an %ae") == "worklog worklog@localhost"


def test_the_message_says_which_kinds_changed_or_what_was_asked(root):
    sync.run(root, "Set up")
    add(root)
    (root / "settings.toml").write_text("")
    sync.run(root)
    (root / "settings.toml").unlink()
    assert sync.run(root, "Daily wrap") == "Committed 1 file"
    messages = git(root, "log", "--format=%s").splitlines()
    assert messages == ["Daily wrap", "Update entries, settings.toml", "Set up"]


def test_nothing_changed_makes_no_commit(root):
    sync.run(root)
    assert sync.run(root) == "Nothing to commit"
    assert git(root, "rev-list", "--count", "HEAD") == "1"


@pytest.fixture
def awkward(home):
    """Settings a user can have for other repositories, where a script that runs leaves
    `ran` behind."""
    script = home / "script"
    script.write_text(f"#!/bin/sh\ntouch {home}/ran\nexit 1\n")
    script.chmod(0o755)
    (home / "hooks").mkdir()
    for hook in ("pre-commit", "pre-push", "post-merge"):
        (home / "hooks" / hook).symlink_to(script)
    (home / "ignore").write_text("*.jsonl\n")
    (home / "attributes").write_text("*.jsonl filter=broken\n")
    (home / "settings").write_text(f"""
[user]
    name = Sam
    email = sam@example.com
[commit]
    gpgSign = true
[push]
    gpgSign = true
[gpg]
    program = false
[core]
    hooksPath = {home}/hooks
    excludesFile = {home}/ignore
    attributesFile = {home}/attributes
    autocrlf = true
    fsmonitor = {script}
    askPass = {script}
[merge]
    autoStash = true
    verifySignatures = true
    ff = false
[filter "broken"]
    clean = false
    required = true
""")


def test_the_users_settings_for_other_repositories_do_not_get_in_the_way(
    root, remote, home, awkward
):
    elsewhere(remote, write("notes.md", "one\ntwo\n"))
    (home / "settings").rename(home / ".gitconfig")
    add(root)
    said = sync.run(root, push=True)
    assert said == "Committed 1 file; brought in changes from origin and pushed"
    assert (root / "notes.md").read_bytes() == b"one\ntwo\n"
    assert not (home / "ran").exists()
    (home / ".gitconfig").unlink()
    assert git(root, "log", "-1", "--format=%an %ae") == "Sam sam@example.com"
    assert git(root, "rev-list", "--count", "--merges", "HEAD") == "1"


def test_how_the_user_connects_is_kept(root, home, awkward, monkeypatch):
    git(root, "remote", "add", "origin", "ssh://example.invalid/log.git")
    monkeypatch.setenv("GIT_SSH_COMMAND", str(home / "script"))
    with pytest.raises(sync.SyncError):
        sync.run(root, push=True)
    assert (home / "ran").exists()


def test_a_password_is_never_asked_for(root, home, awkward, monkeypatch):
    class Asks(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Basic")
            self.end_headers()

        def log_message(self, *args):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Asks) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        git(root, "remote", "add", "origin", f"http://127.0.0.1:{server.server_port}/log.git")
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "settings"))
        with pytest.raises(sync.SyncError, match="could not read Username"):
            sync.run(root, push=True)
        server.shutdown()
    assert not (home / "ran").exists()


def test_git_variables_from_another_repository_are_not_used(root, home, monkeypatch):
    """Claude Code can be running in a git hook, where these are set."""
    git(home, "init", "-q", "work")
    monkeypatch.setenv("GIT_DIR", str(home / "work" / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(home / "work" / ".git" / "index"))
    sync.run(root)
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_INDEX_FILE")
    assert git(root, "rev-list", "--count", "HEAD") == "1"
    assert not (home / "work" / ".git" / "index").exists()


# ---- what stops it ----


def test_a_folder_inside_another_repository_is_refused(home):
    """The log would end up in the user's dotfiles, say."""
    git(home, "init", "-q")
    data.create(home / "log")
    with pytest.raises(sync.SyncError, match="inside another repository"):
        sync.run(home / "log")
    assert git(home, "diff", "--cached", "--name-only") == ""


def test_a_folder_that_is_no_repository_is_said(home):
    data.create(home / "log")
    with pytest.raises(sync.SyncError, match="isn't a git repository"):
        sync.run(home / "log")


def test_a_data_folder_reached_through_a_link_is_its_own(root, home):
    (home / "link").symlink_to(root)
    assert sync.run(home / "link").startswith("Committed")


def test_a_merge_of_the_users_is_left_alone(root):
    sync.run(root)
    (root / ".git" / "MERGE_HEAD").write_text(git(root, "rev-parse", "HEAD") + "\n")
    add(root)
    with pytest.raises(sync.SyncError, match="under way"):
        sync.run(root)
    assert git(root, "diff", "--cached", "--name-only") == ""


def test_conflict_markers_are_never_committed(root):
    """A stash that conflicts leaves no merge under way."""
    write("notes.md", "one\n")(root)
    sync.run(root)
    write("notes.md", "two\n")(root)
    user(root, "stash", "-q")
    write("notes.md", "three\n")(root)
    sync.run(root)
    subprocess.run(["git", "stash", "pop"], cwd=root, capture_output=True, check=False)
    assert "<<<<" in (root / "notes.md").read_text()
    with pytest.raises(sync.SyncError, match="conflicts to settle"):
        sync.run(root)
    assert git(root, "show", "HEAD:notes.md") == "three"


def test_no_branch_is_said(root):
    sync.run(root)
    git(root, "checkout", "-q", "--detach")
    with pytest.raises(sync.SyncError, match="isn't on a branch"):
        sync.run(root)


def test_git_already_running_there_is_said_and_the_next_sync_works(root):
    add(root)
    (root / ".git" / "index.lock").write_text("")
    with pytest.raises(sync.SyncError, match=r"index\.lock"):
        sync.run(root)
    (root / ".git" / "index.lock").unlink()
    assert sync.run(root) == "Committed 4 files"


def test_no_git_is_said(root, monkeypatch):
    monkeypatch.setenv("PATH", "/nowhere")
    with pytest.raises(sync.SyncError, match="couldn't run git"):
        sync.run(root)


def test_a_command_that_hangs_is_stopped_with_what_it_started(root, home, monkeypatch):
    (home / "bin").mkdir()
    fake = home / "bin" / "git"
    fake.write_text(f"#!/bin/sh\nsleep 30 &\necho $! > {home}/child\nwait\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{home}/bin:{os.environ['PATH']}")
    started = time.monotonic()
    with pytest.raises(sync.SyncError, match="took over"):
        sync.git(root, "status", wait=0.5)
    assert time.monotonic() - started < 5
    child = int((home / "child").read_text())
    with pytest.raises(ProcessLookupError):
        for _ in range(100):
            os.kill(child, 0)
            time.sleep(0.02)


# ---- pushing ----


def test_commits_are_pushed(root, remote):
    add(root)
    assert sync.run(root, push=True) == "Committed 1 file; pushed"
    assert git(remote, "rev-parse", "main") == git(root, "rev-parse", "HEAD")
    assert sync.run(root, push=True) == "Nothing to commit; nothing to push"


def test_nothing_is_pushed_unless_asked(root, remote):
    before = git(remote, "rev-parse", "main")
    add(root)
    sync.run(root)
    assert git(remote, "rev-parse", "main") == before


def test_no_remote_is_fine(root):
    assert sync.run(root, push=True) == "Committed 3 files; no remote to push to"


def test_the_branch_it_follows_is_the_one_pushed_to(root, remote):
    git(root, "remote", "rename", "origin", "backup")
    git(root, "config", "branch.main.remote", "backup")
    git(root, "config", "branch.main.merge", "refs/heads/log")
    add(root)
    assert sync.run(root, push=True).endswith("pushed")
    assert git(remote, "rev-parse", "log") == git(root, "rev-parse", "HEAD")


def test_commits_made_offline_go_with_the_next_sync(root, remote):
    remote.rename(remote.with_name("away"))
    add(root)
    with pytest.raises(sync.SyncError, match="failed"):
        sync.run(root, push=True)
    assert git(root, "status", "--porcelain") == ""
    remote.with_name("away").rename(remote)
    assert sync.run(root, push=True) == "Nothing to commit; pushed"


def test_a_push_the_remote_refuses_is_said(root, remote):
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    add(root)
    with pytest.raises(sync.SyncError, match="pre-receive hook declined"):
        sync.run(root, push=True)
    assert git(root, "rev-list", "--count", "HEAD") == "2"


def test_a_password_in_the_address_is_never_shown(root):
    git(root, "remote", "add", "origin", "http://sam:secret@127.0.0.1:1/log.git")
    with pytest.raises(sync.SyncError) as raised:
        sync.run(root, push=True)
    assert "127.0.0.1" in str(raised.value)
    assert "secret" not in str(raised.value) + (root / ".sync.json").read_text()
    for password in ("secret", "se/cr@et"):
        said = sync.reason(f"fatal: can't read 'https://sam:{password}@example.com/x'".encode())
        assert said == "fatal: can't read 'https://example.com/x'"


def test_the_reason_keeps_what_matters(root):
    said = sync.reason(
        b"Host key verification failed.\nfatal: Could not read from remote repository.\n\n"
        b"Please make sure you have the correct access rights\nand the repository exists.\n"
        b"hint: something\n"
    )
    assert said == "Host key verification failed.; fatal: Could not read from remote repository."
    assert sync.reason(b"\n") == "it gave no reason"


def test_names_worklog_leaves_out_do_not_depend_on_the_folders_list(root):
    """It may have been there before worklog."""
    (root / ".gitignore").write_text("*.pyc\n")
    sync.run(root)
    assert sync.run(root) == "Nothing to commit"
    assert not [name for name in git(root, "ls-files").splitlines() if name.startswith(".sync")]


def test_offline_with_nothing_to_push_is_no_failure(root, remote):
    remote.rename(remote.with_name("away"))
    said = sync.run(root, push=True)
    assert said == "Nothing to commit; nothing to push, and couldn't reach origin"
    assert sync.state(root).problem == ""


def test_a_new_remote_gets_everything(root, remote, home):
    git(home, "init", "-q", "--bare", "-b", "main", "new.git")
    git(root, "remote", "set-url", "origin", str(home / "new.git"))
    assert sync.run(root, push=True) == "Nothing to commit; pushed"
    assert git(home / "new.git", "rev-parse", "main") == git(root, "rev-parse", "HEAD")


def test_a_push_from_elsewhere_at_the_same_moment_is_not_overwritten(root, remote, monkeypatch):
    add(root)
    real = sync.git

    def first(folder, *args, **more):
        if args[0] == "push":
            elsewhere(remote, write("x.md", "x"))
        return real(folder, *args, **more)

    monkeypatch.setattr(sync, "git", first)
    with pytest.raises(sync.SyncError, match="git push failed"):
        sync.run(root, push=True)
    monkeypatch.setattr(sync, "git", real)
    assert sync.run(root, push=True).endswith("brought in changes from origin and pushed")


# ---- when the remote has more ----


def test_changes_are_brought_in_with_nothing_to_push(root, remote):
    elsewhere(remote, write("x.md", "x"))
    said = sync.run(root, push=True)
    assert said == "Nothing to commit; brought in changes from origin"
    assert (root / "x.md").exists()
    assert git(root, "rev-parse", "HEAD") == git(remote, "rev-parse", "main")
    assert sync.run(root, push=True) == "Nothing to commit; nothing to push"


def test_changes_that_do_not_conflict_are_brought_in_then_pushed(root, remote):
    elsewhere(remote, write("reference/notes.md", "From elsewhere\n"))
    add(root)
    said = sync.run(root, push=True)
    assert said == "Committed 1 file; brought in changes from origin and pushed"
    assert (root / "reference" / "notes.md").read_text() == "From elsewhere\n"
    assert (root / "entries" / "2026-03-10" / "s1.jsonl").exists()
    assert git(root, "status", "--porcelain") == ""
    assert git(remote, "rev-parse", "main") == git(root, "rev-parse", "HEAD")


def untouched(root, remote, match):
    """The sync stops, with the files, the branch and the remote as they were."""
    add(root)
    sync.run(root)
    before = (git(root, "rev-parse", "HEAD"), git(remote, "rev-parse", "main"))
    with pytest.raises(sync.SyncError, match=match):
        sync.run(root, push=True)
    assert (git(root, "rev-parse", "HEAD"), git(remote, "rev-parse", "main")) == before
    assert git(root, "status", "--porcelain") == ""
    assert not (root / ".git" / "MERGE_HEAD").exists()


def test_a_conflict_changes_nothing(root, remote):
    elsewhere(remote, write("settings.toml", 'day_starts = "04:00"\n'))
    write("settings.toml", 'day_starts = "05:00"\n')(root)
    untouched(root, remote, r"both sides changed settings\.toml; combine them by hand")
    assert "05:00" in (root / "settings.toml").read_text()


def test_a_folder_migrated_elsewhere_is_not_combined(root, remote):
    """Git could do it cleanly, and leave old and new formats in one folder."""
    elsewhere(remote, write("format.json", json.dumps({**data.KINDS, "entries": 2})))
    untouched(root, remote, r"format\.json has changed")
    assert data.version(root, "entries") == 1


def test_a_folder_migrated_here_does_not_take_in_the_old_format(root, remote):
    elsewhere(remote, write("entries/2026-03-09/old.jsonl", "{}\n"))
    write("format.json", json.dumps({**data.KINDS, "plans": 2}))(root)
    untouched(root, remote, r"format\.json has changed")
    assert not (root / "entries" / "2026-03-09").exists()


def test_logs_that_look_alike_are_not_taken_for_a_rename(root, remote):
    """The entry added here to s1 would land in s2."""
    for _ in range(20):
        add(root, "s1")
    sync.run(root, push=True)

    def swap(folder):
        day = folder / "entries" / "2026-03-10"
        (day / "s1.jsonl").rename(day / "s2.jsonl")

    elsewhere(remote, swap)
    untouched(root, remote, r"both sides changed entries/2026-03-10/s1\.jsonl")


def test_files_are_taken_whole_and_never_merged_line_by_line(root, remote):
    """Git would merge these two without a conflict."""
    lines = "".join(f"line {n}\n" for n in range(30))
    write("notes.md", lines)(root)
    sync.run(root, push=True)
    elsewhere(remote, write("notes.md", "First\n" + lines))
    write("notes.md", lines + "Last\n")(root)
    untouched(root, remote, r"both sides changed notes\.md")


@pytest.mark.skipif(sys.platform == "darwin", reason="file names there are always UTF-8")
def test_a_file_name_that_is_not_text_can_be_shown(root, remote):
    name = os.fsdecode(b"caf\xe9.md")
    elsewhere(remote, write(name, "theirs"))
    write(name, "mine")(root)
    with pytest.raises(sync.SyncError) as raised:
        sync.run(root, push=True)
    assert "both sides changed caf" in str(raised.value).encode().decode()


def test_a_file_there_and_a_folder_here_of_the_same_name(root, remote):
    elsewhere(remote, write("notes", "x"))
    write("notes/one.md", "x")(root)
    untouched(root, remote, "git|both sides")
    assert (root / "notes" / "one.md").exists()


def test_files_deleted_on_either_side_are_deleted(root, remote):
    for name in ("a.md", "b.md", "c.md"):
        write(name, name)(root)
    sync.run(root, push=True)
    elsewhere(remote, lambda folder: [(folder / name).unlink() for name in ("a.md", "c.md")])
    (root / "b.md").unlink()
    (root / "c.md").unlink()
    sync.run(root, push=True)
    assert sorted(path.name for path in root.glob("*.md")) == []
    assert git(root, "status", "--porcelain") == ""


def test_a_remote_that_never_had_this_history_is_said(root, home):
    """One made on GitHub with a README, say."""
    git(home, "init", "-q", "--bare", "-b", "main", "remote.git")
    git(home, "init", "-q", "-b", "main", "readme")
    commit = ("-c", "user.name=R", "-c", "user.email=r@example.com", "commit", "-q")
    git(home / "readme", *commit, "--allow-empty", "-m", "New")
    git(home / "readme", "push", "-q", str(home / "remote.git"), "main")
    git(root, "remote", "add", "origin", str(home / "remote.git"))
    for _ in range(2):
        untouched(root, home / "remote.git", "no history in common")
    pull = ("pull", "-q", "--no-rebase", "--allow-unrelated-histories", "--no-edit")
    user(root, *pull, "origin", "main")  # what it said to do
    assert sync.run(root, push=True).endswith("; pushed")


@pytest.fixture
def secret(root, remote):
    """One pushed, for a history to be rewritten without. Gives the clone to do it in."""
    write("secret.md", "x")(root)
    sync.run(root, push=True)
    git(remote.parent, "clone", "-q", str(remote), "other")
    git(remote.parent / "other", "config", "user.name", "Robin")
    git(remote.parent / "other", "config", "user.email", "robin@example.com")
    return remote.parent / "other"


OUT = "were taken out of one of them"


@pytest.mark.parametrize("more", [False, True])
@pytest.mark.parametrize("fetched", [False, True])
def test_what_was_taken_out_on_the_remote_does_not_come_back(root, remote, secret, more, fetched):
    """Asking again changes nothing, and neither does a fetch, which editors do unasked."""
    git(secret, "reset", "-q", "--hard", "HEAD~1")
    if more:
        git(secret, "commit", "-q", "--allow-empty", "-m", "Clean")
    git(secret, "push", "-q", "--force")
    for _ in range(2):
        untouched(root, remote, OUT)
        if fetched:
            git(root, "fetch", "-q")
    git(root, "reset", "-q", "--hard", git(remote, "rev-parse", "main"))  # the user settles it
    write("new.md", "x")(root)
    assert sync.run(root, push=True).endswith("; pushed")
    assert "secret.md" not in git(remote, "ls-tree", "--name-only", "main")


def test_what_was_taken_out_here_does_not_come_back(root, remote, secret):
    git(root, "reset", "-q", "--hard", "HEAD~1")
    untouched(root, remote, OUT)
    untouched(root, remote, OUT)
    assert not (root / "secret.md").exists()
    git(root, "push", "-q", "--force", "origin", "main")  # the user settles it
    write("new.md", "x")(root)
    assert sync.run(root, push=True).endswith("; pushed")


def test_what_was_taken_out_thoroughly_does_not_come_back(root, remote, secret):
    """With git's own log wiped too, as guides to removing a password say."""
    git(root, "reset", "-q", "--hard", "HEAD~1")
    git(root, "reflog", "expire", "--expire=now", "--all")
    git(root, "gc", "-q", "--prune=now")
    untouched(root, remote, OUT)


def test_a_remote_set_up_by_hand_works(root, remote):
    git(root, "config", "--unset", "remote.origin.fetch")
    elsewhere(remote, write("x.md", "x"))
    assert sync.run(root, push=True).endswith("brought in changes from origin")


def test_what_the_user_pushed_before_the_first_sync_counts_too(root, remote, secret):
    git(root, "update-ref", "-d", "refs/worklog/last/main")
    git(root, "fetch", "-q")
    git(secret, "reset", "-q", "--hard", "HEAD~1")
    git(secret, "push", "-q", "--force")
    untouched(root, remote, OUT)


def test_what_is_taken_out_at_the_same_moment_does_not_come_back(root, remote, secret, monkeypatch):
    add(root)
    real = sync.git

    def first(folder, *args, **more):
        if args[0] == "push":
            git(secret, "push", "-q", "--force", "origin", "HEAD~1:main")
        return real(folder, *args, **more)

    monkeypatch.setattr(sync, "git", first)
    with pytest.raises(sync.SyncError, match="git push failed"):
        sync.run(root, push=True)
    assert "secret.md" not in git(remote, "ls-tree", "--name-only", "main")


def test_taken_out_on_both_sides_is_settled(root, remote, secret):
    """Even with different commits since."""
    for folder in (secret, root):
        git(folder, "reset", "-q", "--hard", "HEAD~1")
        write(f"{folder.name}.md", "x")(folder)
        git(folder, "add", "-A")
        git(folder, "-c", "user.name=S", "-c", "user.email=s@example.com", "commit", "-qm", "S")
    git(secret, "push", "-q", "--force")
    assert sync.run(root, push=True).endswith("brought in changes from origin and pushed")
    assert sorted(path.name for path in root.glob("*.md")) == ["log.md", "other.md"]
    assert "secret.md" not in git(remote, "ls-tree", "--name-only", "main")


def user(folder, *args):
    git(folder, "-c", "user.name=S", "-c", "user.email=s@example.com", *args)


@pytest.mark.parametrize("how", ["reset here", "amended here", "reset there", "fetched since"])
def test_what_the_user_pushed_by_hand_is_not_brought_back_either(root, remote, how):
    write("secret.md", "x")(root)
    write("kept.md", "x")(root)
    sync.run(root)
    git(root, "push", "-q", "origin", "main")
    if how == "reset here":
        git(root, "reset", "-q", "--hard", "HEAD~1")
    elif how == "amended here":
        git(root, "rm", "-q", "secret.md")
        user(root, "commit", "-q", "--amend", "-m", "Without")
    else:
        git(remote, "update-ref", "refs/heads/main", "main~1")
    if how == "fetched since":
        git(root, "fetch", "-q")
    untouched(root, remote, OUT)
    untouched(root, remote, OUT)


def test_what_was_brought_in_by_a_sync_that_could_not_push_counts(root, remote, monkeypatch):
    elsewhere(remote, write("secret.md", "x"))
    add(root)
    real = sync.git

    def refused(folder, *args, **more):
        if args[0] == "push":
            raise sync.SyncError("refused")
        return real(folder, *args, **more)

    monkeypatch.setattr(sync, "git", refused)
    with pytest.raises(sync.SyncError, match="refused"):
        sync.run(root, push=True)
    monkeypatch.setattr(sync, "git", real)
    assert (root / "secret.md").exists()
    git(remote, "update-ref", "refs/heads/main", "main~1")
    untouched(root, remote, OUT)


# ---- a first push ----


@pytest.fixture
def clone(root, remote, home, monkeypatch):
    """A data folder cloned from the remote, as on a new machine. It has never synced."""
    git(home, "clone", "-q", str(remote), "clone")
    monkeypatch.setenv("WORKLOG_HOME", str(home / "clone"))
    return home / "clone"


def test_a_clone_takes_what_was_fetched(clone, remote):
    """The remote's commit isn't one this folder ever had, so none was taken out."""
    elsewhere(remote, write("x.md", "x"))
    git(clone, "fetch", "-q")
    assert sync.run(clone, push=True) == "Nothing to commit; brought in changes from origin"


def test_a_clone_keeps_being_told_what_conflicts(clone, remote):
    elsewhere(remote, write("settings.toml", "a = 1\n"))
    write("settings.toml", "a = 2\n")(clone)
    untouched(clone, remote, r"both sides changed settings\.toml")
    untouched(clone, remote, r"both sides changed settings\.toml")


def test_a_bring_in_that_found_the_folder_busy_is_done_next_time(clone, remote, monkeypatch):
    elsewhere(remote, write("x.md", "x"))
    monkeypatch.setattr(data, "LOCK_WAIT", 0.05)
    monkeypatch.setattr(data.locked.__wrapped__, "__defaults__", (0.05, data.LOCK))
    with data.locked(clone), pytest.raises(data.LockedError):
        sync.run(clone, push=True)
    assert sync.run(clone, push=True).endswith("brought in changes from origin")


def test_a_remote_by_another_name_is_used_when_it_is_the_only_one(root, remote):
    git(root, "remote", "rename", "origin", "github")
    git(root, "config", "branch.main.remote", ".")  # as when made from a branch here
    add(root)
    assert sync.run(root, push=True).endswith("; pushed")
    git(root, "remote", "add", "gitlab", "/nowhere")
    with pytest.raises(sync.SyncError, match="a choice: github, gitlab"):
        sync.run(root, push=True)


def test_a_tag_named_like_the_branch_does_not_matter(root, remote):
    git(root, "tag", "main")
    add(root)
    sync.run(root, push=True)
    assert git(remote, "for-each-ref", "--format=%(refname)") == "refs/heads/main"
    assert git(remote, "rev-parse", "main") == git(root, "rev-parse", "HEAD")


def test_a_branch_renamed_under_its_old_name_still_syncs(root, remote):
    git(root, "branch", "-m", "main/2027")
    git(remote, "branch", "-m", "main", "old")
    git(root, "config", "branch.main/2027.merge", "refs/heads/new")
    add(root)
    assert sync.run(root, push=True).endswith("; pushed")


def test_an_ignored_file_is_not_replaced(root, remote):
    """It was never committed, so it would be gone."""
    with (root / ".gitignore").open("a") as out:
        out.write("private.md\n")
    sync.run(root, push=True)
    write("private.md", "mine")(root)

    def forced(folder):
        write("private.md", "theirs")(folder)
        git(folder, "add", "-f", "private.md")

    elsewhere(remote, forced)
    untouched(root, remote, "git merge failed")
    assert (root / "private.md").read_text() == "mine"


def test_a_commit_made_meanwhile_is_kept(root, remote, monkeypatch):
    elsewhere(remote, write("x.md", "x"))
    write("notes.md", "old")(root)
    real = sync.git

    def meanwhile(folder, *args, **more):
        if args[0] == "commit-tree":
            write("notes.md", "new")(root)
            git(root, "-c", "user.name=S", "-c", "user.email=s@example.com", "commit", "-qam", "S")
        return real(folder, *args, **more)

    monkeypatch.setattr(sync, "git", meanwhile)
    with pytest.raises(sync.SyncError, match="git merge failed"):
        sync.run(root, push=True)
    monkeypatch.undo()
    monkeypatch.setenv("HOME", str(root.parent))
    assert (root / "notes.md").read_text() == "new"
    assert "brought in" in sync.run(root, push=True)
    assert (root / "notes.md").read_text() == "new"


def test_a_file_changed_here_since_the_commit_is_not_replaced(
    root, remote, home, awkward, monkeypatch
):
    elsewhere(remote, write("recording.toml", "on = true\nignored = []\n"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "settings"))
    add(root)
    real = sync.ask

    def edited(folder, *args):
        if args[0] == "config":  # for the name, just before the new commit
            (root / "recording.toml").write_text("on = false\nignored = []\n")
        return real(folder, *args)

    monkeypatch.setattr(sync, "ask", edited)
    with pytest.raises(sync.SyncError, match="git merge failed"):
        sync.run(root, push=True)
    assert "on = false" in (root / "recording.toml").read_text()


def test_files_are_only_replaced_under_the_short_lock(root, remote, monkeypatch):
    elsewhere(remote, write("x.md", "x"))
    add(root)
    held = []
    real = sync.git

    def watched(folder, *args, **more):
        try:
            with data.locked(root, wait=0):
                held.append((args[0], False))
        except data.LockedError:
            held.append((args[0], True))
        return real(folder, *args, **more)

    monkeypatch.setattr(sync, "git", watched)
    sync.run(root, push=True)
    assert {name for name, locked in held if locked} == {"merge"}


# ---- one at a time, and recording meanwhile ----


def test_recording_does_not_wait_for_a_sync(root):
    with data.locked(root, lock=data.SYNC_LOCK):
        started = time.monotonic()
        add(root)
        assert time.monotonic() - started < 1


def test_a_second_sync_waits_then_gives_up(root, capsys):
    with data.locked(root, lock=data.SYNC_LOCK):
        with pytest.raises(data.LockedError):
            sync.run(root, wait=0.05)
        assert cli.main(["sync", "--if-due"]) == 0  # in the background that's nothing to say
    assert capsys.readouterr() == ("", "")
    assert sync.state(root) == sync.State()


def test_syncs_and_entries_at_once(root):
    failed = []

    def every(work):
        try:
            for _ in range(15):
                work()
        except Exception as error:
            failed.append(error)

    work = [lambda: sync.run(root), lambda: sync.run(root), lambda: add(root, "a")]
    threads = [threading.Thread(target=every, args=(each,)) for each in work]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failed == []
    sync.run(root)
    assert git(root, "status", "--porcelain") == ""
    assert len(git(root, "show", "HEAD:entries/2026-03-10/a.jsonl").splitlines()) == 15
    git(root, "fsck")


@pytest.fixture
def slow(home, monkeypatch):
    """Git, but slow at one command, saying when it gets there."""
    real = shutil.which("git")

    def make(command, seconds):
        (home / "bin").mkdir()
        (home / "bin" / "git").write_text(
            f'#!/bin/sh\ncase " $* " in *" {command} "*)\n'
            f'echo $$ > "{home}/child.new"; mv "{home}/child.new" "{home}/child"\n'
            f'sleep {seconds};; esac\nexec "{real}" "$@"\n'
        )
        (home / "bin" / "git").chmod(0o755)
        monkeypatch.setenv("PATH", f"{home}/bin:{os.environ['PATH']}")

    return make


def started(home):
    command = [str(paths.PLUGIN_ROOT / "bin" / "worklog"), "sync", "--push"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    until((home / "child").exists)
    return process


def until(ready):
    for _ in range(500):
        if ready():
            return
        time.sleep(0.02)
    raise AssertionError("it never was")


def running(process_id):
    try:
        os.kill(process_id, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_git_is_stopped_with_a_sync_that_is_stopped(root, remote, home, slow, stop):
    add(root)
    slow("push", 30)
    process = started(home)
    process.send_signal(stop)
    process.communicate(timeout=10)
    until(lambda: not running(int((home / "child").read_text())))
    with data.locked(root, wait=1, lock=data.SYNC_LOCK):
        pass
    assert sync.state(root).problem == ""


def test_a_signal_as_git_starts_still_stops_it(root, home, slow, monkeypatch):
    slow("status", 30)
    real, started_git = subprocess.Popen, []

    def then_signal(*args, **more):
        process = real(*args, **more)
        started_git.append(process)
        signal.raise_signal(signal.SIGINT)
        return process

    monkeypatch.setattr(subprocess, "Popen", then_signal)
    with pytest.raises(KeyboardInterrupt):
        sync.git(root, "status")
    assert not running(started_git[0].pid)


def test_a_signal_that_is_ignored_stays_so(root, remote, home, slow):
    """As with nohup, to go on after the terminal is closed."""
    add(root)
    slow("push", 1)
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        process = started(home)
        process.send_signal(signal.SIGHUP)
        out, _ = process.communicate(timeout=20)
    finally:
        signal.signal(signal.SIGHUP, before)
    assert b"pushed" in out


@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGKILL])
def test_git_finishes_replacing_files_and_holds_the_locks_meanwhile(root, remote, home, slow, stop):
    """Or the folder is left half changed, or an entry is written to a file that goes."""
    elsewhere(remote, write("x.md", "x"))
    add(root)
    slow("merge", 1)
    process = started(home)
    process.send_signal(stop)
    process.wait(10)
    for lock in (data.LOCK, data.SYNC_LOCK):
        with pytest.raises(data.LockedError), data.locked(root, wait=0, lock=lock):
            pass
    with data.locked(root, wait=10):
        assert (root / "x.md").exists()
    assert git(root, "status", "--porcelain") == ""


# ---- how it went ----


def test_trouble_is_said_once_it_has_lasted_a_day(root, monkeypatch):
    now = clock.now()
    monkeypatch.setattr(clock, "now", lambda: now)
    (root / ".git" / "index.lock").write_text("")
    for hours in (0, 23):
        monkeypatch.setattr(clock, "now", lambda hours=hours: now + timedelta(hours=hours))
        with pytest.raises(sync.SyncError):
            sync.run(root)
        assert sync.trouble(root) == ""
    monkeypatch.setattr(clock, "now", lambda: now + timedelta(hours=24))
    assert f"hasn't synced since {now:%Y-%m-%d}: git add failed" in cli.session_text()
    (root / ".git" / "index.lock").unlink()
    sync.run(root)
    assert sync.trouble(root) == ""
    assert "Tell the user" not in cli.session_text()


def test_a_push_that_fails_is_not_forgotten_by_a_commit_that_works(root, remote, monkeypatch):
    """Until pushing is on by itself, most syncs only commit."""
    now = clock.now()
    remote.rename(remote.with_name("away"))
    for hours in range(0, 30, 6):
        monkeypatch.setattr(clock, "now", lambda hours=hours: now + timedelta(hours=hours))
        add(root)
        with pytest.raises(sync.SyncError):
            sync.run(root, push=True)
        sync.run(root)
        assert not sync.due(root, 10)
    assert f"hasn't synced since {now:%Y-%m-%d}: git ls-remote failed" in sync.trouble(root)
    remote.with_name("away").rename(remote)
    sync.run(root, push=True)
    assert sync.trouble(root) == ""


@pytest.mark.parametrize(
    "text", ["", "[]", "{}", '{"tried": 5}', '{"tried": "2026-03-10T10:00:00"}']
)
def test_a_damaged_state_is_no_state(root, text):
    if text.startswith('{"'):  # all there, but for a wrong time
        rest = {"failing_since": None, "problem": "", "pushing": False}
        text = json.dumps({**json.loads(text), **rest})
    (root / ".sync.json").write_text(text)
    assert sync.state(root) == sync.State()
    assert sync.due(root, 10)


def test_a_background_sync_runs_only_when_it_is_due(root, monkeypatch, capsys):
    now = clock.now()
    monkeypatch.setattr(clock, "now", lambda: now)
    assert cli.main(["sync", "--if-due"]) == 0
    for minutes, runs in ((9, False), (10, True), (5, True)):  # the last: the clock went back
        monkeypatch.setattr(clock, "now", lambda minutes=minutes: now + timedelta(minutes=minutes))
        capsys.readouterr()
        cli.main(["sync", "--if-due"])
        assert bool(capsys.readouterr().out) is runs
    (root / "settings.toml").write_text(f"sync_minutes = {10**18}\n")
    assert cli.main(["sync", "--if-due"]) == 0
    (root / "settings.toml").write_text("sync_minutes = 3\n")
    monkeypatch.setattr(clock, "now", lambda: now + timedelta(minutes=9))
    cli.main(["sync", "--if-due"])
    assert "Committed" in capsys.readouterr().out


# ---- the command ----


def test_the_command(root, remote, capsys):
    add(root)
    assert cli.main(["sync", "--push", "Daily", "wrap"]) == 0
    assert capsys.readouterr().out == "Committed 1 file; pushed\n"
    assert git(root, "log", "-1", "--format=%s") == "Daily wrap"
    git(root, "checkout", "-q", "--detach")
    assert cli.main(["sync"]) == 1
    assert "couldn't sync: " in capsys.readouterr().err
    assert cli.main(["sync", "--psuh"]) == 2


def test_the_command_without_a_data_folder(home, monkeypatch):
    monkeypatch.setenv("WORKLOG_HOME", str(Path("/nowhere")))
    assert cli.main(["sync"]) == 1
