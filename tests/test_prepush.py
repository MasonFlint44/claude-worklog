"""scripts/prepush.py against throwaway repos, with a fake gitleaks on PATH.

One test per place a blocked term can hide, plus the ways a check must fail closed."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "prepush.py"
ZERO = "0" * 40

GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_ALLOW_PROTOCOL": "file",
}

# Finds a "secret" when its input holds FAKESECRET; logs an error and exits 0, as gitleaks
# can, when FAKE_GITLEAKS_ERR is set; records its arguments.
FAKE_GITLEAKS = """#!/bin/sh
echo "$@" >> "$FAKE_GITLEAKS_LOG"
if [ -n "${FAKE_GITLEAKS_ERR:-}" ]; then echo "11:07PM ERR [git] fatal: bad range" >&2; exit 0; fi
if [ "$1" = stdin ]; then grep -q FAKESECRET && exit 1; exit 0; fi
git log -p --all | grep -q FAKESECRET && exit 1
exit 0
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith("GIT_") and key != "GIT_EXEC_PATH":
            monkeypatch.delenv(key)
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("[init]\n\tdefaultBranch = main\n")
    monkeypatch.setenv("HOME", str(home))
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)
    terms = tmp_path / "terms.txt"
    terms.write_text("# a comment\n\nacme ?corp\n\\bzed\\b\n")
    monkeypatch.setenv("WORKLOG_BLOCKED_TERMS", str(terms))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gitleaks"
    fake.write_text(FAKE_GITLEAKS)
    fake.chmod(0o755)
    monkeypatch.setenv("FAKE_GITLEAKS_LOG", str(tmp_path / "gitleaks.log"))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return tmp_path


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


def commit(cwd, name, content, message="change"):
    path = cwd / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content)
    git(cwd, "add", "-A")
    git(cwd, "commit", "-q", "-m", message)
    return git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def repo(env):
    """A clone whose first, clean commit is already on its remote."""
    origin = env / "origin.git"
    git(env, "init", "-q", "--bare", str(origin))
    work = env / "work"
    git(env, "clone", "-q", str(origin), str(work))
    commit(work, "README.md", "hello\n", "start")
    git(work, "push", "-q", "origin", "main")
    return work


def run(cwd, *args, stdin=""):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=cwd, input=stdin, capture_output=True, text=True
    )
    return result.returncode, result.stderr


def push(cwd, ref="refs/heads/main", remote_sha=None):
    local = git(cwd, "rev-parse", ref)
    remote_sha = remote_sha or git(cwd, "rev-parse", "origin/main")
    return run(cwd, "hook", "origin", "url", stdin=f"{ref} {local} {ref} {remote_sha}\n")


# ---- where a blocked term can hide ----


def test_clean_push_passes(repo):
    commit(repo, "notes.md", "nothing to see\n")
    assert push(repo) == (0, "")


def test_in_a_file(repo):
    sha = commit(repo, "notes.md", "one\ntwo\nwork for Acme Corp\n")
    code, err = push(repo)
    assert code == 1
    assert f"notes.md (at {sha[:7]}):3: work for Acme Corp" in err


def test_in_a_file_name(repo):
    commit(repo, "acmecorp-notes.md", "fine\n")
    code, err = push(repo)
    assert code == 1
    assert "file name acmecorp-notes.md" in err


def test_in_a_renamed_file_name(repo):
    git(repo, "mv", "README.md", "zed.md")
    git(repo, "commit", "-q", "-m", "rename")
    code, err = push(repo)
    assert code == 1
    assert "file name zed.md" in err


def test_binary_contents_are_not_checked_but_names_are(repo):
    commit(repo, "blob.bin", b"\x00\x01 acme corp \xff\x00")
    assert push(repo) == (0, "")
    commit(repo, "zed.bin", b"\x00\x01")
    code, err = push(repo)
    assert code == 1
    assert "file name zed.bin" in err


def test_a_newline_in_a_file_name_cannot_hide_a_file(repo):
    commit(repo, "x\nHEAD:README.md", "fine\n")
    commit(repo, "z.txt", "about Acme Corp\n")
    code, err = push(repo)
    assert code == 1
    assert "z.txt" in err


def test_a_submodule_is_pushed_without_error(repo, env):
    sub = env / "sub"
    git(env, "init", "-q", str(sub))
    commit(sub, "a.md", "sub\n")
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "subm")
    git(repo, "commit", "-q", "-m", "add submodule")
    code, err = push(repo)
    assert (code, err) == (0, "")


def test_in_a_merge_resolution(repo):
    git(repo, "switch", "-q", "-c", "side")
    commit(repo, "a.md", "side\n")
    git(repo, "switch", "-q", "main")
    commit(repo, "b.md", "main\n")
    git(repo, "merge", "-q", "--no-commit", "side")
    (repo / "b.md").write_text("main\nresolved for zed\n")
    git(repo, "add", "b.md")
    git(repo, "commit", "-q", "-m", "merge")
    code, err = push(repo)
    assert code == 1
    assert "resolved for zed" in err


def test_in_a_commit_message(repo):
    commit(repo, "notes.md", "fine\n", "fix for zed")
    code, err = push(repo)
    assert code == 1
    assert "fix for zed" in err


def test_in_the_author_email(repo, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "me@acmecorp.example")
    commit(repo, "notes.md", "fine\n")
    code, err = push(repo)
    assert code == 1
    assert "author t <me@acmecorp.example>" in err


def test_in_a_branch_name(repo):
    git(repo, "switch", "-q", "-c", "zed-fix")
    commit(repo, "notes.md", "fine\n")
    local = git(repo, "rev-parse", "HEAD")
    code, err = run(
        repo, "hook", "origin", stdin=f"refs/heads/zed-fix {local} refs/heads/zed-fix {ZERO}\n"
    )
    assert code == 1
    assert "ref name: refs/heads/zed-fix" in err


def test_in_a_tag_message(repo):
    git(repo, "tag", "-a", "v1", "-m", "release for Acme Corp")
    tag = git(repo, "rev-parse", "v1")
    code, err = run(repo, "hook", "origin", stdin=f"refs/tags/v1 {tag} refs/tags/v1 {ZERO}\n")
    assert code == 1
    assert "release for Acme Corp" in err


def test_in_a_tag_wrapped_in_another_tag(repo):
    git(repo, "tag", "-a", "inner", "-m", "inner about Acme Corp")
    git(repo, "tag", "-a", "outer", "-m", "clean", "inner")
    tag = git(repo, "rev-parse", "outer")
    code, err = run(repo, "hook", "origin", stdin=f"refs/tags/outer {tag} refs/tags/outer {ZERO}\n")
    assert code == 1
    assert "inner about Acme Corp" in err


def test_terms_ignore_case_and_respect_word_boundaries(repo):
    commit(repo, "notes.md", "zedekiah wrote this\n")
    assert push(repo) == (0, "")
    commit(repo, "more.md", "ACMECORP\n")
    code, err = push(repo)
    assert code == 1
    assert "/acme ?corp/" in err


def test_messages_already_on_the_remote_are_not_checked_again(repo):
    # An old public message that matches a term added later can't be fixed, so it mustn't
    # block every push from then on.
    commit(repo, "notes.md", "fine\n", "old message about zed")
    git(repo, "push", "-q", "origin", "main")
    commit(repo, "more.md", "fine\n")
    assert push(repo) == (0, "")


def test_a_new_remote_gets_every_message_checked(repo, env):
    # After pointing origin at a new repository, git's copy of origin's branches is stale,
    # but the remote itself reports the branch as missing.
    commit(repo, "notes.md", "fine\n", "old message about zed")
    git(repo, "push", "-q", "origin", "main")
    git(env, "init", "-q", "--bare", str(env / "public.git"))
    git(repo, "remote", "set-url", "origin", str(env / "public.git"))
    code, err = push(repo, remote_sha=ZERO)
    assert code == 1
    assert "old message about zed" in err


def test_a_force_push_over_unknown_history_checks_every_message(repo):
    commit(repo, "notes.md", "fine\n", "message about zed")
    code, err = push(repo, remote_sha="b" * 40)
    assert code == 1
    assert "message about zed" in err


def test_deleting_a_branch_checks_nothing(repo):
    code, _ = run(repo, "hook", "origin", stdin=f"(delete) {ZERO} refs/heads/old {'a' * 40}\n")
    assert code == 0


def test_all_checks_files_messages_and_refs(repo):
    commit(repo, "docs.md", "a\nb\nzed was here\n", "add docs")
    git(repo, "branch", "acmecorp-old")
    code, err = run(repo, "all")
    assert code == 1
    assert "docs.md" in err
    assert ":3: zed was here" in err
    assert "ref refs/heads/acmecorp-old" in err


def test_all_works_from_a_subfolder(repo):
    (repo / "sub").mkdir()
    commit(repo, "sub/a.md", "zed\n")
    code, err = run(repo / "sub", "all")
    assert code == 1
    assert "sub/a.md" in err


def test_text_checks_stdin_with_a_label(repo):
    code, err = run(repo, "text", "PR body", stdin="Summary\n\nThanks Zed\n")
    assert code == 1
    assert "PR body:3" in err
    assert run(repo, "text", "PR body", stdin="Summary\n") == (0, "")


# ---- secrets ----


def test_a_secret_stops_the_push(repo, env):
    commit(repo, "config.txt", "token = FAKESECRET\n")
    code, err = push(repo)
    assert code == 1
    assert "gitleaks found a secret" in err
    assert "git --log-opts=--all ." in (env / "gitleaks.log").read_text()


def test_a_secret_in_text_is_found(repo):
    code, err = run(repo, "text", "notes", stdin="key FAKESECRET\n")
    assert code == 1
    assert "gitleaks found a secret in notes" in err


# ---- failing closed ----


def test_gitleaks_logging_an_error_is_a_failed_check(repo, monkeypatch):
    monkeypatch.setenv("FAKE_GITLEAKS_ERR", "1")
    commit(repo, "notes.md", "fine\n")
    code, err = push(repo)
    assert code == 2
    assert "gitleaks failed" in err


def test_missing_gitleaks_stops_the_push(repo, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    if subprocess.run(["sh", "-c", "command -v gitleaks"], capture_output=True).returncode == 0:
        pytest.skip("a real gitleaks is on the system PATH")
    commit(repo, "notes.md", "fine\n")
    code, err = push(repo)
    assert code == 2
    assert "gitleaks isn't installed" in err


def test_missing_terms_list_stops_the_push(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKLOG_BLOCKED_TERMS", str(tmp_path / "nowhere.txt"))
    commit(repo, "notes.md", "fine\n")
    code, err = push(repo)
    assert code == 2
    assert "no blocked-terms list" in err


def test_empty_terms_list_stops_the_push(repo, env):
    (env / "terms.txt").write_text("# only a comment\n\n")
    code, err = run(repo, "text", stdin="hello\n")
    assert code == 2
    assert "has no terms" in err


def test_none_checks_secrets_only(repo, monkeypatch):
    monkeypatch.setenv("WORKLOG_BLOCKED_TERMS", "none")
    commit(repo, "notes.md", "acme corp\n")
    assert push(repo) == (0, "")


def test_a_bad_pattern_stops_the_push(repo, env):
    (env / "terms.txt").write_text("good\n(unclosed\n")
    code, err = run(repo, "text", stdin="hello\n")
    assert code == 2
    assert "terms.txt:2" in err


def test_unexpected_hook_input_stops_the_push(repo):
    code, err = run(repo, "hook", "origin", stdin="not four fields\n")
    assert code == 2
    assert "unexpected pre-push input" in err


def test_non_utf8_text_is_still_checked(repo):
    commit(repo, "latin.txt", "caf\xe9 zed\n".encode("latin-1"))
    code, err = push(repo)
    assert code == 1
    assert "latin.txt" in err
