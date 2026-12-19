# Design

The decisions behind worklog. `PLAN.md` says how it gets built; this file says what it
is and why. Settled decisions aren't reopened without the author.

## What it is

A Claude Code plugin that keeps a work log without the user writing it. Hooks record
when and where work happens; Claude adds short notes about what happened; skills turn
that record into a day plan, a wrap, a standup, a weekly wrap, card dates and reports.

Principles:

- **Process and data are separate.** The plugin holds the process and updates freely.
  The user's data lives in its own folder and is never touched by an update except
  through a migration the user runs.
- **Nothing is posted without the user's say-so.** Skills draft; a write to Slack,
  Jira or any other system happens only when the user asks for that one write, and is
  read back after.
- **Light in every session.** Worklog runs in every Claude Code session, so what it
  puts in front of Claude is small: a short logging text at session start, and skill
  descriptions. Exact work (dates, sums, checks) is done by scripts.
- **Defaults, not rules.** Every limit, standard and table can be changed or turned off.

## The data folder

- Found by `WORKLOG_HOME` (setup always sets it in Claude Code's settings), else the
  default `~/.local/share/worklog`. A `WORKLOG_HOME` that isn't a full path to an existing
  folder counts as no data folder, not as the default. With no data folder, worklog does
  nothing.
- A git repository: local only, or with a private remote. Setup refuses a public remote.
  Every change is committed and pushed in the background, retried when offline.
- One machine writes. More than one is on the roadmap.
- Formats:
  - **Entries** (what hooks and Claude record): JSONL, one file per session per day, so
    parallel sessions never write to the same file.
  - **Ledgers and metrics:** CSV.
  - **Settings and tables:** TOML.
  - **Prose** (day plans, wraps, preps, briefs, drafts): Markdown.
- One version for the whole folder, in `format.json`. Scripts support only the current
  format. A folder behind the plugin stops worklog with a message to run the migration;
  a folder ahead of the plugin is read but never written. Migrations are numbered and
  commit before and after. Add-ons keep their own version and migrations.
- History is added to rather than rewritten. Something already shared with someone is
  corrected with a dated addendum; anything else can be edited, since git keeps every
  version. A day's time totals are frozen when its wrap is done.

## Recording

Three sources, each doing what it's best at:

- **The message hook** records each message: time, session, folder, branch, and kind.
  Typed messages are told apart from reports by their text: a background task's report
  starts with `<task-notification>`, a subagent's or another session's message with
  `<agent-message`. A scheduled or `/loop` prompt arrives as plain text; it's found
  afterwards from the transcript's origin field, the one thing worklog reads there.
- **The action hook** records what got done through Claude: commits, PRs opened and
  merged, reviews posted, card comments and moves, messages sent, deploys. The tool
  names it matches are a table add-ons extend.
- **Claude's notes.** A short logging text, given at session start and again after
  compaction, asks Claude to add one line when something worth remembering happens:
  `worklog log <kind> "<text>"`, quietly, without mentioning it. The kinds: `start`
  (the first message on something, even a question, or a switch), `done`, `decided`,
  `found`, `changed`, `waiting`, `people`, `stopped`. Lines are written to make sense a
  month later; routine steps, Claude's own coding choices, unsettled ideas, secrets,
  personal matters and opinions about people are left out.

The user chooses the logging text at setup: the default, a custom copy (never
overwritten; `doctor` says when the default changes), or off. Recording times and
actions is a separate switch.

`/worklog:logging` shows and changes logging for three scopes: this session (the
default; turning it off removes what the session recorded), this folder (added to the
ignored folders),
or everywhere. Ignored folders get nothing at all.

### Which card

A session can move between cards; Claude doesn't guess a card per line. The card is
known, in order, from:

1. the branch name, when it carries the card id (a setting, on by default; the pattern
   comes from the team's projects);
2. a branch already matched to a card;
3. a `start` note naming the card when work moves to it without a branch;
4. otherwise the wrap asks once about the stretch, and the answer is kept for the branch.

## Time

Terms: a **session** is one Claude Code conversation. An **entry** is one recorded row:
a message, an action or a note. A **task** is what a session is on, from a `start` to
the next `start`, `done`, `stopped`, or a stop that applies to all sessions. Its time
has a **category** and may carry **tags**. A **block** is a planned slot in the day plan.

- Time goes to the session the user typed in last. Finishing something stops only its
  own session; lunch, breaks, meetings and the end of the day stop all of them.
- A session idle past a limit stops counting; after the day's end a shorter silence
  stops the clock. Work before 6:00 AM belongs to the day before.
- Categories, chosen by the first rule that fits:
  1. a scheduled meeting, preparing for it, or writing it up → `meetings`
  2. lunch or a break → `break`
  3. reviewing another person's work (a PR, other code, a design) → `reviews`
  4. planning and wrapping up the user's days, and looking after worklog → `process`; a
     change to the plugin or an add-on that's on a card is `work`
  5. training, reading, trying things out → `learning`
  6. helping with work that's someone else's to get done → `support`
  7. paperwork and everyday messages (email, the standup, expenses) → `admin`
  8. work that's the user's to get done, with a card or not → `work`
  9. known but fitting none of these → `other` (flagged when it grows)
  10. unknown → `untracked`

  `work` is broad, so it comes after the ones it would otherwise take from. Learning and
  admin leave it anything that's for a particular piece of work, such as an email about it.
  Meetings count what they cost, so prep and the write-up are in; acting on what came out is
  `work`. An unscheduled call counts as whatever it's about: pairing on the user's own card
  is `work`. Scheduled pairing looks like a meeting, so it's one unless the user says not.
- Tags: `focus` (an hour or more on one task with no switch, break or meeting: what
  happened, not what was planned, which the day ledger compares), `unplanned` (on something
  that wasn't in the day plan), `lunch` and `after-hours` are computed; `testing`, `comms`
  and `incident` are recorded. `testing` goes by what the time is for: finding out whether
  a change works counts, even with a script that's kept; building something doesn't, a
  change's automated tests and the test runs along the way included.
- Categories and tags are tables, so a team can add one.

## Configuration

Three kinds, each with stable ids, layered defaults → add-ons → user:

- **Settings:** single values, each with a type, default and description.
- **Tables:** rows such as categories, card kinds, the card workflow, deploy steps,
  day types, wait types and **standards** (practices with an id, text, on/off, their
  numbers, the skills and card statuses they apply to, and optionally a script check). A
  row can be added, changed, moved or turned off. `worklog guide` gives each skill the
  standards that are on and apply to it.
- Every layer has the same files: `settings.toml`, and `tables/<table>.toml` with a section
  per row. An add-on and the user write only what they change. The reason for a change is
  a comment, and git has its date.
- A mistake in a file is reported, and what it would have changed stays as it was. The
  exception is a misspelled skill or status, where the list is used as written. While a
  listed add-on is off, a name worklog doesn't know may be that add-on's, so it
  isn't called a mistake; `worklog settings list` shows it.
- Nothing is cached: reading the files takes under a tenth of a second.
- **Skills** and the shared **guide** they load: the ground rules. Each skill runs
  `worklog guide <skill>` as it loads, and its output joins the prompt. In the data folder,
  `guides/ground-rules.md` replaces the rules and `skills/<skill>.md` adds to one skill. An
  add-on can only add to a skill, in `worklog/skills/<skill>.md`, and can't loosen "write
  only when asked": what's posted in the user's name is theirs to decide. Its team-wide
  conventions are standards, which the user can see and turn off. The command
  exits 0 and says any problem in its output, since a failed load-time command stops the
  whole skill. Claude Code can turn those commands off (`disableSkillShellExecution`), so
  each skill also says to run the command when the rules aren't shown.

TOML because Python reads it without dependencies, it allows comments, and it doesn't
guess types (YAML reads `12:40` as 760 and `no` as false).

Setup shows the main settings with their defaults and asks, with an "accept all
defaults" option.

## Add-ons

A team's rules, card kinds, deploy steps, connectors and skills ship as their own
plugin, depending on worklog. Add-ons are listed in the data folder's settings by full
id, `plugin@marketplace`. Worklog finds them through `claude plugin list --json`, which
gives each plugin's current folder and whether it's on for the folder Claude Code runs
in, project settings included; it's asked only when settings list add-ons, from
`$CLAUDE_PROJECT_DIR`, since it applies a project's settings only from the project's top
folder. The session-start hook asks, and passes the answer to that session's commands in
their environment; there's no shared copy, since an add-on can be on in one project and
off in another. A plugin's folder changes with every update and old folders stay on disk
for a while, so worklog never keeps a folder of its own. Plugins loaded with
`--plugin-dir` aren't in that list; how an add-on is tried out during development is
settled with the add-on skeleton. An add-on only adds to worklog: removing or turning it
off stops its rules from the next session, keeps its data, and `doctor` reports it if
it's still listed.

## Skills

Run by Claude when they fit: `daily-plan`, `daily-wrap`, `daily-standup`,
`weekly-wrap`, `card-plan`, `card-update`, `meeting-prep`, `meeting-debrief`,
`time-off`, `deploy-prep`, `deploy`, `pr-review`, `report`.

Run only when the user types them (`disable-model-invocation`, so they cost no context):
`setup`, `doctor`, `migrate`, `settings`, `logging`, `log`.

Claude itself records through the `worklog` command on the plugin's `bin/` path.

## Requirements

macOS, Linux and WSL; Python 3.11+, `git`, `jq`, `gitleaks`. The first version works
with Jira, Slack and Outlook. No model is required: worklog uses whatever model the user
has chosen.

## Safety and privacy

- Before the data folder is pushed, its commits are scanned by gitleaks, and checked
  for anything recorded from an ignored folder.
- The calendar is read as needed, but little of it is kept: the title, times, the user's
  response, the people when they matter, and at most a sentence on what the meeting is
  about. A description's text isn't copied, and its links and passcodes are never saved or
  shared. A private event is "busy".
- Setup adds "ask first" permission rules for writes to Slack, Jira and any system an
  add-on names.

## Testing and releases

- Unit tests for the scripts, shell tests for the hooks with sample inputs, and
  `claude plugin eval` suites for the logging text and each skill, all on generated
  fake data.
- Versions follow semver. Until 0.1.0 each PR bumps the patch; below 1.0 a release with
  a data migration bumps the minor version. Releases are tagged `worklog--v<version>`
  and listed in the `claude-toolbox` marketplace.
