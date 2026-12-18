#!/usr/bin/env python3
"""Check what's about to become public: gitleaks for secrets, and a scan for private terms
(names, IDs, internal systems) from a list kept outside this repository.

    scripts/prepush.py hook [REMOTE URL]   git's pre-push hook: the refs being pushed, on stdin
    scripts/prepush.py all                 every tracked file and every commit message
    scripts/prepush.py text [LABEL]        text on stdin: a PR description, release notes, an issue

Private terms: one Python regular expression per line, matched ignoring case, in
$WORKLOG_PRIVATE_TERMS (default ~/.config/claude-worklog/private-terms.txt). Blank lines
and lines starting with # are skipped. Without the file, only gitleaks runs.

Exit status: 0 clean, 1 something found, 2 something couldn't be checked.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ZERO = "0" * 40
DEFAULT_TERMS = Path.home() / ".config" / "claude-worklog" / "private-terms.txt"


@dataclass
class Finding:
    where: str  # "path:line (commit abc1234)", "commit abc1234 message", "label:line"
    term: str
    text: str


class CheckError(Exception):
    """Something couldn't be checked; the push stops rather than passing unchecked."""


def terms_path() -> Path:
    return Path(os.environ.get("WORKLOG_PRIVATE_TERMS") or DEFAULT_TERMS)


def load_terms(path: Path) -> list[re.Pattern[str]]:
    terms = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            terms.append(re.compile(line, re.IGNORECASE))
        except re.error as error:
            raise CheckError(f"{path}:{number}: not a valid pattern ({error})") from error
    return terms


def scan(lines, terms):
    """lines: (where, text) pairs. Each line is reported once, for the first term it matches."""
    for where, text in lines:
        for term in terms:
            if term.search(text):
                yield Finding(where, term.pattern, text.strip())
                break


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True, text=True)
    if result.returncode:
        raise CheckError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def known(sha: str) -> bool:
    return (
        subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True
        ).returncode
        == 0
    )


def commits_to_push(local_sha: str, remote_sha: str) -> list[str]:
    """The commits this push adds, oldest first. A new branch, or a force-push over history
    this clone doesn't have, gets every commit not already on a remote."""
    if remote_sha != ZERO and known(remote_sha):
        spec = [f"{remote_sha}..{local_sha}"]
    else:
        spec = [local_sha, "--not", "--remotes"]
    return git("rev-list", "--reverse", *spec).split()


def message_lines(sha: str):
    short = sha[:7]
    for text in git("log", "-1", "--format=%B", sha).splitlines():
        yield f"commit {short} message", text


def added_lines(sha: str):
    """Each added line with its file and line number in the new version."""
    short = sha[:7]
    path, number = "?", 0
    diff = git("diff-tree", "-p", "--root", "--no-color", "--no-ext-diff", "-M", "--format=", sha)
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else line[4:]
            yield f"file name {path} (commit {short})", path  # file names are public too
        elif line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            number = int(match.group(1)) if match else 0
        elif line.startswith("+"):
            yield f"{path}:{number} (commit {short})", line[1:]
            number += 1
        elif not line.startswith("-") and not line.startswith("\\"):
            number += 1


def tracked_lines():
    root = Path(git("rev-parse", "--show-toplevel").strip())
    for name in git("ls-files", "-z").split("\0"):
        if not name:
            continue
        yield name, name  # file names are public too
        try:
            text = (root / name).read_text()
        except (UnicodeDecodeError, OSError):
            continue  # binary or unreadable: gitleaks still sees it
        for number, line in enumerate(text.splitlines(), 1):
            yield f"{name}:{number}", line


def all_messages():
    for sha in git("rev-list", "--all").split():
        yield from message_lines(sha)


def gitleaks(*args: str, stdin: str | None = None) -> bool:
    """True when gitleaks finds nothing."""
    if not shutil.which("gitleaks"):
        raise CheckError("gitleaks isn't installed, so secrets can't be checked")
    result = subprocess.run(
        ["gitleaks", *args, "--no-banner", "--redact"], input=stdin, capture_output=True, text=True
    )
    if result.returncode == 1:
        return False
    if result.returncode:
        raise CheckError(f"gitleaks {' '.join(args)} failed: {result.stderr.strip()[-300:]}")
    return True


def report(findings: list[Finding], leaks: list[str]) -> int:
    for f in findings:
        print(f"prepush: private term /{f.term}/ at {f.where}: {f.text}", file=sys.stderr)
    for where in leaks:
        print(
            f"prepush: gitleaks found a secret in {where}; run gitleaks with -v to see it",
            file=sys.stderr,
        )
    return 1 if findings or leaks else 0


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "hook"
    try:
        path = terms_path()
        if path.is_file():
            terms = load_terms(path)
        else:
            print(f"prepush: no private-terms file at {path}; only gitleaks runs", file=sys.stderr)
            terms = []
        findings: list[Finding] = []
        leaks: list[str] = []

        if mode == "text":
            label = argv[1] if len(argv) > 1 else "text"
            text = sys.stdin.read()
            findings += scan(
                ((f"{label}:{n}", line) for n, line in enumerate(text.splitlines(), 1)), terms
            )
            if not gitleaks("stdin", stdin=text):
                leaks.append(label)
        elif mode == "all":
            findings += scan(tracked_lines(), terms)
            findings += scan(all_messages(), terms)
            if not gitleaks("git", "."):
                leaks.append("the repository's history")
        elif mode == "hook":
            for line in sys.stdin.read().splitlines():
                _, local_sha, _, remote_sha = line.split()
                if local_sha == ZERO:
                    continue  # a deleted branch pushes nothing
                commits = commits_to_push(local_sha, remote_sha)
                for sha in commits:
                    findings += scan(message_lines(sha), terms)
                    findings += scan(added_lines(sha), terms)
                if commits:
                    span = (
                        f"{commits[0]}^..{local_sha}"
                        if len(git("rev-list", "--parents", "-1", commits[0]).split()) > 1
                        else local_sha
                    )
                    if not gitleaks("git", f"--log-opts={span}", "."):
                        leaks.append(f"{commits[0][:7]}..{local_sha[:7]}")
        else:
            print(__doc__, file=sys.stderr)
            return 2
        return report(findings, leaks)
    except CheckError as error:
        print(f"prepush: couldn't check: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
