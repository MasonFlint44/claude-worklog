# Design

The decisions behind worklog. `PLAN.md` says how it gets built; this file says what it
is and why. Settled decisions aren't reopened without the author.

## What it is

A Claude Code plugin that keeps a work log without the user writing it. Hooks record
when and where work happens; Claude adds short notes about what happened; skills turn
that record into a day plan, a wrap, a standup, a weekly wrap, card dates and reports.

Principles:

- **Process and data are separate.** The plugin holds the process and updates freely.
  The user's data lives in its own folder. An update changes it only through a migration,
  which runs by itself, after a commit it can be undone from.
- **Nothing is posted without the user's say-so.** Skills draft; a write to Slack,
  Jira or any other system happens only when the user asks for that one write, and is
  read back after.
- **Light in every session.** Worklog runs in every Claude Code session, so what it
  puts in front of Claude is small: a short logging text at session start, and skill
  descriptions. Exact work (dates, sums, checks) is done by scripts.
- **Defaults, not rules.** Every limit, standard and table can be changed or turned off.
- **Other systems are taken as they are.** Worklog's tables describe how the user works,
  not what Jira or GitHub may say: a status, kind or other value it doesn't know is kept
  and pointed out, never refused.

## The data folder

- Found by `WORKLOG_HOME` (setup always sets it in Claude Code's settings), else the
  default `~/.local/share/worklog`. A `WORKLOG_HOME` that isn't a full path to an existing
  folder counts as no data folder, not as the default. With no data folder, worklog does
  nothing. A folder without `format.json` isn't set up: it could be any folder, so worklog
  writes nothing in it and says so.
- A git repository: local only, or with a private remote. Setup refuses a public remote.
- One machine writes. More than one is on the roadmap.
- Formats, by what the files are for:
  - **What scripts record** is JSONL: entries, day plans, cards, follow-ups, records, the
    last read of the board.
  - **Numbers to add up** are CSV: the ledgers. The columns are named once, and it opens in a
    spreadsheet.
  - **Writing** is Markdown: wraps, preps, debriefs, drafts, project notes.
  - **What the user sets** is TOML: settings, and tables, people and channels included.
- Layout:

  ```
  format.json                            each kind of file's version
  recording.toml                         on or off, and the ignored folders
  settings.toml  tables/  guides/  skills/    the user's changes, and their calendar
  entries/<date>/<session>.jsonl         the log itself
  plans/<workday>.jsonl                  day plans
  cards/<card>.jsonl                     what happened to each card
  follow-ups/follow-ups.jsonl            waits and action items
  records/<kind>.jsonl                   decisions, lessons, the track record, 1:1s
  wraps/<workday>.md, <week>.md          daily and weekly wraps
  meetings/  drafts/                     preps and debriefs; text not posted yet
  ledgers/                               what's worked out: time
  board/board.jsonl                      the last read of the board, and changes since
  projects/<project>.md                  notes on each project
  ```

- **Entries** are the log, one file per session per day, so parallel sessions never write to
  the same file. What was typed is never kept, only when and where. The date is the
  calendar's: recording runs on every message, so it uses no settings, and which workday a
  late night belongs to is worked out on reading. **Ledgers** are worked out from them and
  the cards, which have what the user agreed to (an estimate, a due date).
- **Drafts** are deleted once posted and checked; git keeps a copy. One the user posted by
  hand can't be told, so the weekly wrap asks about drafts left for 14 days (a setting).
- **`recording.toml`** is apart from the settings so every open session, whatever its version,
  reads the same one: a folder that's just been ignored is ignored everywhere at once. Its
  format only ever gains optional fields. Missing or damaged, nothing is recorded, since
  what's private isn't known; worklog says so at once, on the user's next message.

### Keeping it in git

- `worklog sync` commits what changed and pushes it. In the background that's at most every
  10 minutes (a setting), since a commit for each message would be hundreds a day and the
  entries are on disk either way. Finished work, such as a wrap, syncs at once.
- One sync runs at a time, behind a lock of its own, so recording never waits for git. A
  migration holds the same lock, so a sync from any version, old sessions included, waits
  while it runs. After a crash one may commit a folder that's half migrated; nothing is
  missing from it, and the migration goes on from there.
- Offline, commits wait for the next sync that gets through.
- A push only ever adds to the remote. Nothing is pushed, and the user is told, when the
  remote
  - has commits that aren't here. The user brings them in: git merging two versions of a log,
    or taking one session's for another's that was renamed, could put an entry where it
    doesn't belong, so worklog doesn't do it unasked. One machine writes, so it's rare.
  - no longer has commits it had, such as when a password was taken out, since pushing would
    bring them back. Git's own log of the remote's branch says what it had. Before git 2.31
    that log can miss what a clone started with, so 2.31 is the oldest supported.

  A branch that isn't on the remote yet, or a new remote, gets everything.
- Stopping a sync stops git too, before the lock is let go.
- It commits only when the data folder is a repository of its own. Inside another, such as
  the user's dotfiles, the log would end up there.
- It never waits for an answer, such as a password, and ignores the user's hooks, commit
  signing and ignore lists, which are meant for other repositories.
- Being offline for a while is normal, so a failure is said at session start only once it
  has lasted a day, with the reason.

### Changing the format

- `format.json` holds a version for each kind of file. A session looks up only the kind it's
  using, so anything else can be added to the file later.
- One rule says where a session writes. When its version is the folder's, it uses the normal
  folder. When it isn't, or it can't tell, it adds entries in `migrate/<kind>-<its version>/`
  and does nothing else with that kind until the versions match. So:
  - a session still open from before an update keeps recording, and asks to be restarted for
    anything else;
  - an updated session records before the folder is migrated, however long that takes;
  - old and new formats never mix, and the folder a file is in says its version.

  Every release relies on this rule, so it was there from the start.
- A card's event can gain a field that can be left out without a new version: an older one
  skips it, and never saves that line again. Anything that changes what's already there, or
  that an older version would lose on saving, means a new version.
- A migration runs by itself, in the background, when a kind is in an older format or
  anything is waiting in `migrate/`. It holds the lock syncs use, so only one session runs
  it and no sync commits it halfway:
  1. Commit the folder as it is. If that fails, nothing has been touched.
  2. Set the old files aside: under the short lock, rename what changed (`entries/`, or for
     settings `settings.toml`, `tables/`, `guides/` and `skills/`) into a new folder in
     `migrate/`, then update `format.json`. The folder's name starts with the kind and its
     version, so every version knows those files are missing, and is new each time, so no
     session writes there.
  3. Convert them into another folder, made fresh each time, and check that they load. This
     is outside the lock, so nothing waits.
  4. Put them back, with any entries waiting in `migrate/` from this version or an older one.
     Each file is put back and removed from `migrate/` under one hold of the lock, so nothing
     is added in between. Lines already there are left out, and a file is never written over.
     Then commit.
- After a crash or a failure it runs again: what was set aside is still there, and a line
  that's already back isn't added twice. Until it's done, plans, cards and settings can't be used,
  and reading entries says some are missing. The user gets one line when it's done; a failure
  says what still works and what to do, and `/worklog:migrate` retries, or asks when a
  migration needs a decision.
- A file or folder in the data folder can be a link, such as settings kept with the user's
  dotfiles. Links are followed, never replaced or moved: a relative one would break in
  `migrate/`.
- Nothing saves a path into `migrate/`, where files don't stay. Records name each other by
  day, session or card. Notes do link to files, so a migration keeps their names.
- A short lock covers finding where to write and writing there, so a file can't move in
  between. Sessions wait two seconds for it, so nothing may hold it longer: rename under it,
  convert outside it. It's why the hooks are Python: shell on macOS has no such lock.
- Add-ons have their own kinds. Each migration is tested on sample data in every older format.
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
- **The action hook** records what got done through Claude: commits, PRs opened, marked ready and
  merged, reviews posted, card comments and moves, messages sent, deploys. The tool
  names it matches are a table add-ons extend. The board as worklog knows it is the last
  read saved plus the card changes recorded since, so Claude's own changes show at once
  and nothing rewrites the saved read.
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
- Lunch or a break ends at the user's next message. A meeting doesn't: people type during
  meetings, and Claude notes a start whenever something new begins. It ends when the user says
  so or, without that, at its planned end. With neither, the wrap asks.
- A session idle past a limit stops counting; after the day's end a shorter silence
  stops the clock.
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
  that wasn't in the plan at the time), `lunch` and `off-hours` are computed; `testing`, `comms`
  and `incident` are recorded. `testing` goes by what the time is for: finding out whether
  a change works counts, even with a script that's kept; building something doesn't, a
  change's automated tests and the test runs along the way included.
- Categories and tags are tables, so a team can add one.

### Days and dates

- The user's week is a table with a row per weekday: whether they work, and from when to
  when. The calendar is a table of the dates that differ, each with a kind: holiday, time
  off, freeze, caution or key date. Being tables, a team's add-on can bring its dates, and
  the user can turn one off.
- A kind says what it rules out: work, card work, releases, or releases that aren't
  low-risk. That's all the code knows about it, so a team adds its own kinds, such as a day
  for other projects. When kinds overlap, what one rules out stays out.
- A date has a `start_date`, and an `end_date` when it's longer than a day. Time off can be
  for part of one day, with a `start_time`, an `end_time` or both, which also covers
  finishing early once. The names say which are dates and which are times.
- Dates that repeat are listed one by one. A change to a weekday, a date or a kind of day
  with any mistake in it is said and left out whole, since half of one could make a wrong
  day.
- `worklog dates` does the counting, so Claude doesn't. The days from one date to another
  leave out the first and include the last: the notice a change gives. It says what was
  left out and why, when an add-on that isn't on may have had dates, and when a date is past
  the last holiday it knows, since later ones may be missing.
- Work past midnight counts toward the day before, until 4:00 AM (the `day_starts` setting):
  a wrap at 12:30 is for the day that's ending. That's only for the log, the plan and the
  wrap. Due dates, messages and "tomorrow" go by the calendar, and entries keep their real
  time. Between midnight and then, skills are told both days.

### Cards

- The board says what status a card is in. Worklog keeps what the board doesn't: when work
  really started, the estimate, the due date and why it moved, what blocked it, and the plan.
- What happened is saved once, with its reason, and only added to. Where a card stands, its
  moves, notice, blocked days and result are worked out from that, so no second copy can
  disagree.
- Each event has the day it happened, which can be earlier than when it's recorded. They're
  read in that order, and one that can't be right, such as closing a card twice, is refused.
  A wrong one is undone by another event, so the history stays.
- The first due date is what was agreed; changing it is a move and needs a reason. Its
  notice is the working days from when people were told to the old date. Clearing the date
  is a move whose new date isn't known yet, and setting it later finishes that move.
- Blocked means it can't be worked on until something is cleared. Paused means it could be,
  but it's set aside for now, whoever decided that. A pause says who did, and clears the due
  date.
- A move is agreed or it isn't, which is said once the new date is known. It's agreed with
  whoever is owed the date or, after a pause that someone else decided, with them: agreeing
  to a pause isn't agreeing to the date that follows. When there was more than one pause,
  it's whoever decided the last.
- Whether moved dates have to be agreed is a standard, off by default, since many people set
  their own dates. With it on, a move isn't saved without the answer, so Claude asks. With
  it off, it's never asked or shown. Reports skip moves without an answer.
- The result compares the first time it was finished with the due date then. Rework after
  that isn't a missed date, so reopening clears the date and the next one is a new agreement.

### Follow-ups

- A **wait** is something someone else owes the user. An **action item** is something the user
  does by a date. Both are numbered from one list, and what happened to each is saved once and
  only added to, like a card's.
- When to nudge is worked out: so many working days after the last ask or nudge, by the wait's
  type. The types are a table, with separate numbers for the first nudge and the ones after it.
  A type can have no numbers, when each wait's date is set by hand.
- An earlier date can always be set by hand, when something depends on the answer. A later one
  needs a reason, so a list can't be cleared by pushing dates back. A nudge starts the count
  again.
- A question that hasn't been sent yet is a wait with a date to send it by. The count starts
  once it's sent.
- Before a nudge or a late question is drafted, Claude looks for an answer: where it was asked,
  the card or pull request, and a search for the subject since then. `worklog follow-ups` says
  so beside what's due, so every skill that uses the list does it.
- An action item has one date, never a condition, and moving it needs a reason. One that
  repeats stays open: when it's done, or skipped with a reason, it gets its next date by its
  pattern, which moving it once doesn't change. Dates already missed aren't made up.
- The sweep is over when nothing is due today or earlier.

### Decisions, lessons, the track record and 1:1s

- Four lists, each numbered from 1: **decisions**, **lessons**, the **track record** and the
  **1:1 record**. What happened to each is saved once and only added to, like a card's. They
  share a folder and code called `records`, but that isn't a name anyone has to know: commands,
  skills and docs call each list by its own.
- A decision says who made it. When it changes, the new one takes its place under the same
  number and the old one stays below it, so there's one line that's in force and no two can
  disagree.
- A decision can end by itself: on a date, that day included, or when a card is closed. It can
  also end when something else happens, which worklog can't see, so it says to end it then. The
  end is that decision's own: one that takes its place has another, or none. One that would
  already be over when it's made isn't saved, since nobody would see it.
- A lesson says what happened, what was learned and what changed because of it. One that nothing
  has changed for says so. A general one is a principle, so it needs no incident. Where a lesson
  is still to be shared, such as a retro, is kept until it has been.
- The track record is one line for each thing the user's work amounted to, with a link, and
  what went wrong is in it as plainly as what went well. Its types are a table: delivered,
  quality, helping others, initiative, feedback and misses. A line says what came of the work,
  not that the process was followed, so routine sign-offs, counts of reviews and small slips
  that affected nobody stay out, unless they keep happening. How dates went is worked out
  from the cards.
- The 1:1 record is what was said, by date and person. A question to ask next time is a
  follow-up, and a decision made there is a decision, so each has one home.
- Changing what one of these says corrects it, and has no date of its own. Changing a
  decision is something that happened, so it does.

### People, projects, channels and meetings

- They're tables, so an add-on can bring its team's and the user can change any of them. Each
  fact is in one row, and rows name each other by id: a project names who hears about its
  dates, a channel names the posts it takes and the projects it's for.
- **Who hears that a date moved** comes from the card's project, or from the `tell` setting
  when the card has none or its project doesn't say. The card shows it, so nobody has to look
  it up. A handover is an edit to the project's row on the day. Until then it's an action
  item, since a planned date can move.
- **Where a post goes:** the kinds of post are a table. A channel takes the kinds it lists, for
  the projects it lists, or for every project. When no channel takes one, worklog says to ask
  rather than guess.
- Whoever a row names but can't be found is said, never left out, and so is an add-on that's
  off here, whose rows may be missing.
- **Meetings:** the calendar says when a meeting is. The table says what it needs: what to
  prepare, how long that takes, and how many working days before. It's matched by its title.
- **Project notes** are Markdown the user and Claude both write: what the system is, where
  things are, and what to know before touching it. A decision, a question to ask or a person
  has a place of its own, so the notes don't repeat them.

### The board

- Claude reads the board through whatever connects to it. Settings say where it is, what to
  ask it, and how a card's link is written.
- Worklog keeps the last read, with its time, and any change to a card seen or made since. So
  when the board can't be read there's an answer that says how old each part is. A new read
  replaces the old one: the history is the board's.
- It's never the word on a card. Before a card is quoted to anyone it's read again on the
  board. That read can be saved for the one card.
- What a board has is kept, not refused: a status the workflow doesn't have is named, and a
  title is put on one line.

### Pull requests

- GitHub knows which of the user's pull requests are open, whose move each one is and when
  they merged, so worklog reads that and saves no copy, which would have to be kept matching.
- A review on the user's own ready PR is due a nudge by the same numbers as a wait, from when
  it was marked ready or a review was last asked for. A draft isn't out with anyone, so it's
  the user's move. So is a PR with feedback not answered yet, or ready to merge.
- A wait is saved only for what GitHub can't know, such as that someone was nudged, or that
  the user needs another team's PR. It can name its PR. Nothing closes it unseen: once the PR
  is merged or closed the list says so, and Claude closes it and does what was to come next.
- Every skill that needs this list reads it in the same place. When GitHub can't be read,
  that's said.

### Planned and actual

- Actual time, in every category, comes from the entries, whether or not there was a plan.
- It's compared with what the plan said at the time. Time that has passed can't be planned
  again: a block that has begun can end early or run longer, and one that's over can't
  change. Work is matched by what it's on, not by the slot: the planned card done two hours
  later was planned.
- The **reserve** is time the plan keeps free for what comes up: unplanned work, and things
  that run over. Unplanned is the work itself, and the tag for it. The wrap compares the two,
  which shows whether enough is set aside.
- A plan that's kept up to date would make any day look good, so the wrap also lists what
  was added, moved and dropped once the day was going. Changes before the first block begins
  are still making the plan.

## Configuration

Three kinds, each with stable ids, layered defaults → add-ons → user:

- **Settings:** single values, each with a type, default and description.
- **Tables:** rows such as categories, card kinds, the card workflow, deploy steps,
  the week, the calendar, kinds of day, wait types, track-record types, people, projects,
  kinds of post, channels, meetings and **standards** (practices with an id, text, on/off,
  their numbers, the skills and card statuses they apply to, and optionally a script check).
  A row can be added, changed, moved or turned off. `worklog guide` gives each skill the
  standards that are on and apply to it.
- Standards reach Claude only in worklog's skills, and most work happens outside them. So
  a standard the user needs kept everywhere has a check that a hook enforces. There's one
  so far, off by default (see Reviewed before a PR is ready).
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

### Reviewed before a PR is ready

Marking a pull request ready is what tells people about it, so that's the point the review
comes before. A written rule wasn't enough: Claude opened PRs without the review it was told to
do. With this standard on, there's one way to get a PR ready, and it includes the review.

- Three skills, one job each. `pr-review` finds problems and never changes code.
  `fix-findings` fixes or answers them, whoever found them. `create-pr` opens the PR, runs the
  other two on it, and marks it ready when the user says so, after reading it themselves.
- A PR opens as a draft. That's a setting, since not everyone wants the step, and GitHub doesn't
  offer drafts for every private repository. Without it, the review comes before the PR opens.
- The review is recorded in the log, with the commit it covers, once nothing is left to fix.
- Findings on the user's own PR stay in the chat. On a PR others can see, the user reads the
  fixes and the replies before they go out, and one yes covers both.
- A hook stops any other way of opening a PR or marking one ready: `gh pr create`, `gh pr ready`,
  or a connector's tool for it, from the action hook's table. It also stops one whose commit
  isn't the reviewed one, or that has changes not committed, which the review would have missed.
  A draft needs no review to open.
- Only the user can skip the review, for one PR, by answering a prompt. In a session that
  skips prompts, it's refused.
- It's the one hook that blocks on purpose. When it can't tell, it refuses a command that
  may open a PR or mark one ready, and says the hook needs fixing; letting it through would
  bring back what it stops. It isn't run in ignored folders, or before worklog is set up.
- It stops forgetting, not working around it on purpose: a script can still open a PR.
- The log shows which PRs were reviewed first and which weren't, so the weekly wrap and the
  report can say whether the standard holds.
- That every review comment is answered before a merge is a standard of its own.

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
`time-off`, `deploy-prep`, `deploy`, `pr-review`, `create-pr`,
`fix-findings`, `report`.

Run only when the user types them (`disable-model-invocation`, so they cost no context):
`setup`, `doctor`, `migrate`, `settings`, `logging`, `log`.

Claude itself records through the `worklog` command on the plugin's `bin/` path.

## Requirements

macOS, Linux and WSL; Python 3.11+, `git`, `gitleaks`. The first version works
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

- Unit tests for the scripts, tests that run the hooks with sample inputs, and
  `claude plugin eval` suites for the logging text and each skill, all on generated
  fake data.
- Versions follow semver. Until 0.1.0 each PR bumps the patch; below 1.0 a release with
  a data migration bumps the minor version. Releases are tagged `worklog--v<version>`
  and listed in the `claude-toolbox` marketplace.
