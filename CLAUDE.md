# claude-worklog

A Claude Code plugin that keeps a work log: hooks record sessions, Claude adds short
notes, and skills plan and wrap the day from that record. The user's data lives in a
separate folder; this repository holds only the process.

- `plugin/` is the plugin and the only folder users receive. Everything else (tests,
  docs, tooling) stays here.
  - `plugin/bin/worklog` is the command: a POSIX shell launcher that finds a Python
    3.11+ and runs `plugin/lib/main.py`; the code is the `worklog` package in
    `plugin/lib/`.
  - `plugin/hooks/hooks.json` holds the hooks, which call
    `"${CLAUDE_PLUGIN_ROOT}/bin/worklog" hook <name>`.
  - `plugin/guides/ground-rules.md` is what every skill loads first, through
    `worklog guide`.
  - `plugin/config/` holds the default settings and tables, in the same files an add-on
    (`worklog/`) and the data folder use; `plugin/lib/worklog/config.py` layers them and
    lists each table's fields.
  - `plugin/lib/worklog/data.py` is the data folder's format: each kind of file's version,
    where a session may write, and the lock. Versions already released rely on those rules
    and on `recording.toml`, so they can't change.
  - `plugin/evals/` holds the `claude plugin eval` cases; `claude plugin eval` only reads
    them from inside the plugin.
- `docs/PLAN.md` is the build plan, one pull request at a time; `docs/design.md` holds
  the settled decisions. Both are canon: a settled decision isn't reopened without the
  author. A change to either goes in its own commit with the reason.
- `docs/roadmap.md` is what's deliberately left for later.

- `scripts/sample_data.py` makes a data folder for an invented person, for tests and evals.
  A pull request that adds a store adds to it.

## Verify before committing

```
uv run ruff format
uv run ruff check
uv run pytest
claude plugin validate --strict plugin
uv lock --check
```

Evals cost money and aren't run in CI. Run the suite before a PR that changes what Claude
sees; while iterating, one run each:

```
claude plugin eval plugin --scaffold --ablation none --runs 1 --no-publish --max-cost-usd 1
```

`githooks/pre-push` runs `scripts/prepush.py` (gitleaks, and a check for blocked terms
from a list kept outside the repo) on what's about to be pushed. Turn it on once per
clone: `git config core.hooksPath githooks`.
Text that's public but never in git (a PR description, an issue, release notes) goes
through `scripts/prepush.py text "<label>"` on stdin before it's posted.

The check reads text files only. An image or other binary file is looked at before it's
committed: a screenshot can show what no text scan can see.

`uv run --with pillow scripts/make_icon.py` redraws `plugin/.claude-plugin/icon.png`.

## Rules

- Runtime is Python 3.11+ standard library only (`tomllib` for config). Dev tools stay
  in the uv dev group.
- A hook never fails loudly: it runs in every session, and Claude Code shows a failure
  only in verbose mode. Any `worklog hook …` call exits 0 and logs its error to
  `$CLAUDE_PLUGIN_DATA/hook-errors.log` for `doctor`, at every layer: `bin/worklog`
  (no usable Python, or code that fails to run), `lib/main.py` (code that can't load),
  and `run_hook` in `cli.py`.
- Output from another tool (`claude`, `git`, a connector) is checked for shape, and a
  failure is reported as "couldn't check", never read as an empty answer.
- Shell scripts and hooks run on macOS and Linux: POSIX tools only, no GNU-only flags
  such as `date -d` or `sed -i`.
- Tests and evals use fake data only. Nothing in this repository may name a real
  person, team, company system, card, channel or ID; the blocked-terms check enforces it.
- Version: `plugin/.claude-plugin/plugin.json`, `pyproject.toml` and the newest
  `CHANGELOG.md` entry agree (`tests/test_repo.py` checks it). Until 0.1.0, each PR
  bumps the patch version. Run `uv lock` after a bump.
- Skills are written for the current Claude models: plain steps with their reasons, a
  description that says when to use the skill, and exact work (dates, sums, checks) in
  scripts. No emphasis, no rules added for a single incident.
- Every skill loads the ground rules (`plugin/guides/ground-rules.md`), with these three,
  which `tests/test_guide.py` checks. Without the first, the skill is blocked outside auto
  mode; the last is for users who have load-time commands turned off. A rule only some
  skills need goes in those skills, not here.
  - in the frontmatter, `allowed-tools` with
    `Bash("${CLAUDE_PLUGIN_ROOT}/bin/worklog" guide <skill>), Bash(worklog guide <skill>)`
  - on its own line: ``!`"${CLAUDE_PLUGIN_ROOT}/bin/worklog" guide <skill>` ``
  - after it: ``If no ground rules are shown above, run `worklog guide <skill>` first.``
- Each PR is one idea, with its tests, docs and CHANGELOG line.
