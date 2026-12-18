#!/usr/bin/env python3
"""Check what's about to become public: gitleaks for secrets, and blocked terms (words
that shouldn't appear in this repository) from a list kept outside it.

    scripts/prepush.py hook [REMOTE URL]   git's pre-push hook: the refs being pushed, on stdin
    scripts/prepush.py all                 the files at HEAD and the whole history's commits
    scripts/prepush.py text [LABEL]        text on stdin: a PR description, release notes, an issue

On a push it checks the files in each pushed commit (names, and the contents of text
files), the message, author and committer of every commit the remote doesn't have yet,
the ref names, and the message of each tag pushed. Checking the files, not the diffs,
covers renames and merge resolutions alike. A term added and removed within one push
isn't seen, and nor is anything inside a binary file: look at an image before committing
it. gitleaks checks every commit for secrets.

Blocked terms: one Python regular expression per line, matched ignoring case, in
$WORKLOG_BLOCKED_TERMS (default ~/.config/claude-worklog/blocked-terms.txt). Blank lines
and lines starting with # are skipped. A missing or empty list stops the push; set
WORKLOG_BLOCKED_TERMS=none to check for secrets only.

Exit status: 0 clean, 1 something found, 2 something couldn't be checked.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ZERO = "0" * 40
DEFAULT_TERMS = Path.home() / ".config" / "claude-worklog" / "blocked-terms.txt"
LOG = "--format=author %an <%ae>%ncommitter %cn <%ce>%n%B"


class CheckError(Exception):
    """Something couldn't be checked; the push stops rather than passing unchecked."""


def load_terms() -> list[re.Pattern[str]]:
    setting = os.environ.get("WORKLOG_BLOCKED_TERMS", "")
    if setting == "none":
        return []
    path = Path(setting) if setting else DEFAULT_TERMS
    if not path.is_file():
        raise CheckError(f"no blocked-terms list at {path} (WORKLOG_BLOCKED_TERMS=none to skip)")
    terms = []
    for number, line in enumerate(path.read_text(errors="replace").split("\n"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            terms.append(re.compile(line, re.IGNORECASE))
        except re.error as error:
            raise CheckError(f"{path}:{number}: not a valid pattern ({error})") from error
    if not terms:
        raise CheckError(f"{path} has no terms (WORKLOG_BLOCKED_TERMS=none to skip)")
    return terms


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True)
    if result.returncode:
        raise CheckError(f"git {' '.join(args)}: {result.stderr.decode(errors='replace').strip()}")
    return result.stdout.decode(errors="replace")


def numbered(label: str, text: str):
    for number, line in enumerate(text.split("\n"), 1):
        yield f"{label}:{number}", line


def files_at(commit: str):
    """Every file's name, and each text file's contents, at a commit. Files are looked up by
    object id, so no file name, however odd, can shift what is read."""
    entries = []
    for entry in git("ls-tree", "-r", "-z", "--full-tree", commit).split("\0"):
        if entry:
            info, name = entry.split("\t", 1)
            _, kind, oid = info.split()
            entries.append((kind, oid, name))
    blobs = [(oid, name) for kind, oid, name in entries if kind == "blob"]
    batch = "".join(f"{oid}\n" for oid, _ in blobs).encode()
    result = subprocess.run(["git", "cat-file", "--batch"], input=batch, capture_output=True)
    if result.returncode:
        raise CheckError(f"git cat-file: {result.stderr.decode(errors='replace').strip()}")
    out, at, short = result.stdout, 0, commit[:7]
    for kind, _, name in entries:
        if kind != "blob":  # a submodule: its own repository, not this one's content
            yield f"file name {name} (at {short})", name
    for oid, name in blobs:
        header_end = out.index(b"\n", at)
        header = out[at:header_end].split()
        if len(header) != 3 or header[0].decode() != oid:
            raise CheckError(f"git cat-file: unexpected answer for {name}")
        size = int(header[2])
        raw = out[header_end + 1 : header_end + 1 + size]
        at = header_end + 1 + size + 1
        yield f"file name {name} (at {short})", name
        if b"\0" not in raw[:8000]:  # git's test for a binary file
            yield from numbered(f"{name} (at {short})", raw.decode(errors="replace"))


def commit_lines(spec: list[str]):
    """Author, committer and message of each commit `git log` gives for spec."""
    for block in git("log", "-z", LOG, *spec).split("\0"):
        if block.strip():
            yield from numbered("commit", block)


def scan(lines, terms):
    """(where, line) pairs that match a term; each line once, for its first term."""
    found = []
    for where, text in lines:
        for term in terms:
            if term.search(text):
                found.append(f"/{term.pattern}/ at {where}: {text.strip()[:160]}")
                break
    return found


def gitleaks(*args: str, stdin: str | None = None) -> bool:
    """True when gitleaks ran cleanly and found nothing. It can log an error and still exit 0
    (when git fails, say), so any ERR line counts as a failed check."""
    if not shutil.which("gitleaks"):
        raise CheckError("gitleaks isn't installed, so secrets can't be checked")
    result = subprocess.run(
        ["gitleaks", *args, "--no-banner", "--no-color", "--redact"],
        input=stdin,
        capture_output=True,
        text=True,
        errors="replace",
    )
    output = result.stdout + result.stderr
    if result.returncode not in (0, 1) or re.search(r"\bERR\b", output):
        raise CheckError(f"gitleaks failed: {output.strip()[-300:]}")
    return result.returncode == 0


def check_push(stdin: str, terms) -> tuple[list[str], list[str]]:
    found, commits, published = [], [], []
    for line in stdin.split("\n"):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 4:
            raise CheckError(f"unexpected pre-push input: {line!r}")
        local_ref, local_sha, remote_ref, remote_sha = parts
        if local_sha == ZERO:
            continue  # a deleted ref publishes nothing
        found += scan([("ref name", local_ref), ("remote ref name", remote_ref)], terms)
        obj = local_sha
        while git("cat-file", "-t", obj).strip() == "tag":  # a tag can wrap another tag
            body = git("cat-file", "-p", obj)
            found += scan(numbered(f"tag {local_ref}", body), terms)
            obj = body.split("\n", 1)[0].removeprefix("object ").strip()
        if git("cat-file", "-t", obj).strip() != "commit":
            raise CheckError(f"{local_ref} doesn't point at a commit")
        if obj not in commits:
            commits.append(obj)
            found += scan(files_at(obj), terms)
        # What the remote holds, as it told git during this push (not git's local copy of
        # its branches, which can be stale). Unknown here, as after a force-push over history
        # this clone lacks, it excludes nothing.
        if (
            remote_sha != ZERO
            and subprocess.run(
                ["git", "cat-file", "-e", f"{remote_sha}^{{commit}}"], capture_output=True
            ).returncode
            == 0
        ):
            published.append(remote_sha)
    if not commits:
        return found, []
    found += scan(commit_lines([*commits, "--not", *published]), terms)
    clean = gitleaks("git", "--log-opts=--all", ".")
    return found, [] if clean else ["this repository"]


def main(argv: list[str]) -> int:
    mode = argv[0] if argv else "hook"
    sys.stdin.reconfigure(errors="replace")
    try:
        terms = load_terms()
        if mode == "hook":
            found, leaks = check_push(sys.stdin.read(), terms)
        elif mode == "all":
            found = scan(files_at(git("rev-parse", "HEAD").strip()), terms)
            found += scan(commit_lines(["--all"]), terms)
            refs = git("for-each-ref", "--format=%(refname)").split()
            found += scan(((f"ref {ref}", ref) for ref in refs), terms)
            leaks = [] if gitleaks("git", "--log-opts=--all", ".") else ["this repository"]
        elif mode == "text":
            label = argv[1] if len(argv) > 1 else "text"
            text = sys.stdin.read()
            found = scan(numbered(label, text), terms)
            leaks = [] if gitleaks("stdin", stdin=text) else [label]
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except CheckError as error:
        print(f"prepush: couldn't check: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # any crash stops the push: unchecked isn't clean
        print(f"prepush: couldn't check: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    for item in found:
        print(f"prepush: blocked term {item}", file=sys.stderr)
    for where in leaks:
        print(
            f"prepush: gitleaks found a secret in {where}; see it with `gitleaks git -v`",
            file=sys.stderr,
        )
    return 1 if found or leaks else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
