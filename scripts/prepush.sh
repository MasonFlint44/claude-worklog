#!/bin/sh
# Checks what's about to be pushed: gitleaks for secrets, and the private-terms scan for
# anything from the author's private setup (names, IDs, systems) that must not be public.
#
#   scripts/prepush.sh          as git's pre-push hook: reads the refs being pushed on stdin
#   scripts/prepush.sh --all    every tracked file and every commit message, by hand
#
# Private terms: one extended regex per line, matched ignoring case, in $WORKLOG_PRIVATE_TERMS, default
# ~/.config/claude-worklog/private-terms.txt; blank lines and lines starting with # are
# skipped. The list lives outside this repository on purpose. Exits 1 on any finding.
set -u
zero=0000000000000000000000000000000000000000
terms=${WORKLOG_PRIVATE_TERMS:-$HOME/.config/claude-worklog/private-terms.txt}
status=0

patterns=$(mktemp) || exit 1
trap 'rm -f "$patterns"' EXIT
if [ -f "$terms" ]; then
  grep -v -e '^#' -e '^[[:space:]]*$' "$terms" > "$patterns" || true
else
  echo "prepush: no private-terms file at $terms; skipping that scan" >&2
fi

scan_text() {  # $1: label; text on stdin. Returns 1 on a finding: it runs in a pipe.
  [ -s "$patterns" ] || { cat > /dev/null; return 0; }
  found=$(grep -n -i -E -f "$patterns") || return 0
  echo "prepush: private terms in $1:" >&2
  echo "$found" | sed 's/^/  /' >&2
  return 1
}

check_range() {  # $1: a git revision range, such as main..HEAD or a single root commit
  if command -v gitleaks > /dev/null 2>&1; then
    gitleaks git --no-banner --redact --log-opts="$1" . > /dev/null 2>&1 \
      || { echo "prepush: gitleaks found a secret in $1 (run: gitleaks git --log-opts=\"$1\" -v)" >&2; status=1; }
  else
    echo "prepush: gitleaks isn't installed; secrets weren't checked" >&2
    status=1
  fi
  git log --format='%H%n%B' "$1" | scan_text "commit messages ($1)" || status=1
  git log -p --format= "$1" | grep '^+' | grep -v '^+++' | scan_text "added lines ($1)" || status=1
}

if [ "${1:-}" = "--all" ]; then
  git ls-files -z | xargs -0 cat 2> /dev/null | scan_text "tracked files" || status=1
  git log --format='%H%n%B' | scan_text "commit messages" || status=1
  if command -v gitleaks > /dev/null 2>&1; then
    gitleaks git --no-banner --redact . > /dev/null 2>&1 \
      || { echo "prepush: gitleaks found a secret (run: gitleaks git -v)" >&2; status=1; }
  else
    echo "prepush: gitleaks isn't installed; secrets weren't checked" >&2
    status=1
  fi
  exit $status
fi

while read -r local_ref local_sha remote_ref remote_sha; do
  [ "$local_sha" = "$zero" ] && continue          # a deleted branch pushes nothing
  if [ "$remote_sha" = "$zero" ]; then
    # A new branch: everything not already on the remote.
    base=$(git rev-list "$local_sha" --not --remotes | tail -n 1)
    if [ -n "$base" ]; then
      parent=$(git rev-parse -q --verify "$base^") && check_range "$parent..$local_sha" \
        || check_range "$local_sha"
    fi
  else
    check_range "$remote_sha..$local_sha"
  fi
done
exit $status
