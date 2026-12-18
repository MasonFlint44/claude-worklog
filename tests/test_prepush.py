"""scripts/prepush.py against throwaway repos, with a fake gitleaks on PATH."""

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


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A clean git environment, a terms file, and a fake gitleaks that finds nothing unless
    the text it's given contains FAKESECRET."""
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
    terms.write_text("# people\n\nacme ?corp\n\\bzed\\b\n")
    monkeypatch.setenv("WORKLOG_PRIVATE_TERMS", str(terms))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gitleaks"
    fake.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = stdin ]; then grep -q FAKESECRET && exit 1; exit 0; fi\n'
        'git log -p --all | grep -q "^+.*FAKESECRET" && exit 1; exit 0\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return tmp_path


def git(cwd, *args):
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
    ).stdout.strip()


def commit(cwd, name, text, message="change"):
    path = cwd / name
    path.write_text(text)
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", message)
    return git(cwd, "rev-parse", "HEAD")


@pytest.fixture
def repo(env):
    """A clone with one clean commit already on its remote."""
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


def push_line(cwd, remote_sha):
    local = git(cwd, "rev-parse", "HEAD")
    return f"refs/heads/main {local} refs/heads/main {remote_sha}\n"


def test_clean_push_passes(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "notes.md", "nothing to see\n")
    assert run(repo, "hook", stdin=push_line(repo, base)) == (0, "")


def test_term_in_an_added_line_names_file_line_and_commit(repo):
    base = git(repo, "rev-parse", "HEAD")
    sha = commit(repo, "notes.md", "one\ntwo\nwork for Acme Corp\n")
    code, err = run(repo, "hook", stdin=push_line(repo, base))
    assert code == 1
    assert f"notes.md:3 (commit {sha[:7]})" in err
    assert "work for Acme Corp" in err


def test_term_in_a_new_file_name(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "acmecorp-notes.md", "fine\n")
    code, err = run(repo, "hook", stdin=push_line(repo, base))
    assert code == 1
    assert "file name acmecorp-notes.md" in err


def test_term_in_a_commit_message(repo):
    base = git(repo, "rev-parse", "HEAD")
    sha = commit(repo, "notes.md", "fine\n", "fix for zed")
    code, err = run(repo, "hook", stdin=push_line(repo, base))
    assert code == 1
    assert f"commit {sha[:7]} message" in err


def test_terms_match_whole_patterns_ignoring_case(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "notes.md", "zedekiah and ACMECORP\n")
    code, err = run(repo, "hook", stdin=push_line(repo, base))
    assert code == 1
    assert "/acme ?corp/" in err
    assert "/\\bzed\\b/" not in err


def test_new_branch_checks_only_commits_not_on_the_remote(repo):
    commit(repo, "old.md", "zed\n")
    git(repo, "push", "-q", "origin", "main")  # already public; not this push's problem
    git(repo, "switch", "-q", "-c", "topic")
    commit(repo, "new.md", "clean\n")
    local = git(repo, "rev-parse", "HEAD")
    assert run(repo, "hook", stdin=f"refs/heads/topic {local} refs/heads/topic {ZERO}\n") == (0, "")


def test_force_push_over_unknown_history_checks_unpushed_commits(repo):
    commit(repo, "notes.md", "acme corp\n")
    unknown = "1234567" * 5 + "12345"
    code, err = run(repo, "hook", stdin=push_line(repo, unknown))
    assert code == 1
    assert "notes.md:1" in err
    assert "gitleaks found" not in err


def test_deleting_a_branch_checks_nothing(repo):
    code, _ = run(repo, "hook", stdin=f"(delete) {ZERO} refs/heads/old {'a' * 40}\n")
    assert code == 0


def test_all_reports_file_and_line_and_file_names(repo):
    commit(repo, "docs.md", "a\nb\nzed was here\n")
    commit(repo, "acmecorp.txt", "x\n")
    code, err = run(repo, "all")
    assert code == 1
    assert "docs.md:3" in err
    assert "at acmecorp.txt:" in err


def test_text_mode_checks_stdin_with_a_label(repo):
    code, err = run(repo, "text", "PR body", stdin="Summary\n\nThanks Zed\n")
    assert code == 1
    assert "PR body:3" in err
    assert run(repo, "text", "PR body", stdin="Summary\n") == (0, "")


def test_gitleaks_finding_stops_the_push(repo):
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "config.txt", "token = FAKESECRET\n")
    code, err = run(repo, "hook", stdin=push_line(repo, base))
    assert code == 1
    assert "gitleaks found a secret" in err


def test_missing_gitleaks_is_an_error_not_a_pass(repo, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    if subprocess.run(["sh", "-c", "command -v gitleaks"], capture_output=True).returncode == 0:
        pytest.skip("a real gitleaks is on the system PATH")
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "notes.md", "fine\n")
    code, err = run(repo, "hook", stdin=push_line(repo, base))
    assert code == 2
    assert "gitleaks isn't installed" in err


def test_missing_terms_file_warns_and_runs_gitleaks_only(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("WORKLOG_PRIVATE_TERMS", str(tmp_path / "nowhere.txt"))
    base = git(repo, "rev-parse", "HEAD")
    commit(repo, "notes.md", "acme corp\n")
    code, err = run(repo, "hook", stdin=push_line(repo, base))
    assert code == 0
    assert "only gitleaks runs" in err


def test_a_bad_pattern_is_an_error(repo, env):
    (env / "terms.txt").write_text("good\n(unclosed\n")
    code, err = run(repo, "text", stdin="hello\n")
    assert code == 2
    assert "terms.txt:2" in err
