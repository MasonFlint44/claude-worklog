# Build plan

How worklog gets built: one pull request at a time, in this order. `design.md` holds
the decisions behind it.

worklog replaces the author's own private setup, so some steps refer to it: it's where
the behaviours come from, and it's what the first real data is imported from. That work
happens outside this repository, and none of its data comes here.

## Rules for every PR

- One idea, small enough to review in one sitting, with its tests, docs and CHANGELOG
  line.
- The description says what was carried over from the previous setup, what changed,
  and what was left out.
- **Every skill PR opens with an inventory** of the previous version's behaviours (each
  step, check and rule, and the scripts it used), each marked kept, changed or dropped
  with a reason. What's kept also says where it goes: worklog when it would help anyone,
  the team's add-on, or the author's own settings. The author reviews the inventory
  before the skill is written.
- Each skill PR carries its `claude plugin eval` suite, run locally before the PR
  (`--max-cost-usd` and `--ablation none` while iterating). Evals aren't run in public CI.
- Tests and evals use fake data from the sample data-folder generator (PR 5).
- Before each push: gitleaks and the blocked-terms check (`scripts/prepush.py`), also
  run on PR descriptions and release notes before they're posted.
- A practice not everyone follows is a standard, off by default, and is built with the skill
  that uses it. A standard is only for what's worth a reminder: each one that's on is more
  for Claude to keep in mind. How to write code belongs in each project's own `CLAUDE.md`,
  since standards reach Claude only in worklog's skills.
- Skills are written fresh, for the current models; scripts are ported where the logic
  is good.
- Shell is portable: no GNU-only `date -d` or `sed -i`.
- Versions: 0.0.x, a patch bump per PR, until 0.1.0 (PR 36); `plugin.json`,
  `pyproject.toml` and the CHANGELOG agree.

## Checkpoints

Each PR is reviewed on its own. These look at what one PR can't show, and what they find is
fixed in a PR of its own before the next one starts.

- **After PR 11, the whole codebase:** the same thing done in two ways, code that's more
  complicated than it needs to be, commands that differ for no reason, and whether the design
  and the code still agree.
- **After PR 15, a trial with Claude:** a fresh session with the sample data and ordinary
  requests, to see whether it picks the right commands.
- **After PR 17, security and privacy:** what's recorded, what's pushed and what could leak,
  before any real history goes in.
- **After PR 26, a pretend week with Claude,** from Monday's plan to the weekly wrap, to see
  whether each day feeds the next and small mistakes build up. And the whole codebase again,
  before the rest of the skills copy how the daily ones are built.
- **Before 0.1.0 (PR 36), everything once more,** with setup on a clean machine.

## Phase 0: Foundation

1. **Repo skeleton.** The `plugin/` folder and its manifest, license, README, contributor
   `CLAUDE.md`, pyproject (Python 3.11+), CI (lint, tests on Ubuntu and macOS,
   `claude plugin validate --strict`), CHANGELOG, `docs/design.md`, `docs/roadmap.md`,
   this plan, the pre-push checks, and the icon.
2. **Walking skeleton.** One small hook, `bin/worklog` and session-start text, with one
   eval case, to prove the platform before building on it:
   - `bin/` is on the PATH of Claude's Bash tool; hooks call
     `"${CLAUDE_PLUGIN_ROOT}/bin/worklog"`; the command finds itself from `$0` and stops
     with a clear message below Python 3.11 (macOS's `/usr/bin/python3` is 3.9).
   - Session-start text arrives at start and again after compaction, and stays well
     under the 10,000-character cap.
   - The data folder is found in an eval run, where `WORKLOG_HOME` and user settings
     don't exist: the default folder is used.
   - Add-on discovery works for an installed plugin. A `--plugin-dir` copy isn't in
     `claude plugin list`; that's settled with the add-on skeleton.
3. **Shared guide and customization.** The ground rules every skill loads: draft, and
   write nothing others would see unless the user asks, then read the write back; drafts
   don't mention worklog or private notes; never make up a value (a missing one is a
   "needs: …" placeholder); read live values where they live; a failed or "couldn't
   check" result is never read as clean, and another source is offered rather than
   switched to, unless it's a named fallback; compute dates, and run `date` before
   writing or reasoning from the current time; read the calendar as needed but keep
   little of it, with a private event just "busy". The user's settings, standards and
   instruction files change only on a yes. A rule only some skills need goes in those
   skills: decisions (PRs 15, 24 and 29), addendums (PRs 24 to 26 and 28) and standards
   (PR 4). Plus per-skill extra-instructions files, from the user or an add-on, and
   replacing the rules, which only the user can do.
4. **Config and tables.** TOML in layers (defaults → add-ons → user); settings with
   type, default and description; tables with stable row ids (add, change, turn off);
   categories, tags and standards (core ships a few: a date in every "when" answer, on;
   a silent-card limit in working days, off; a WIP limit, off; cards only move forward,
   off), each naming the skills and, where it matters, the card statuses it covers; the
   card workflow (statuses, the comment on entering each, optional gates), simple by
   default (To Do, In Progress, Blocked, Review, Done); card kinds (Feature, Bug fix, Ops,
   Maintenance, Investigation, Tracking); add-ons
   listed in settings, found through `claude plugin list` (PR 2) at session start, their
   skill instructions passed to `worklog guide`; `worklog settings get/list`. No cache:
   reading the files is fast enough, and one shared copy would be wrong where an add-on
   is on in one project and off in another. `worklog guide` gives a skill the standards
   that are on and apply to it, with the line that goes with them: when a request would
   break one, say so plainly and offer what would meet it; the user decides.
5. **Data folder and stores.** Where each store goes; `format.json` with a version for each
   kind of file, the rule for what a session may use, and the lock (`design.md`, Changing the
   format); `recording.toml`; entries, one JSONL file per session per day, readers
   skipping a torn last line; the append-only day plan, with what it said at any time and
   what changed, and `worklog plan`; the workday, from the `day_starts` setting; the sample
   data-folder generator. Each later store sets its own columns or fields, with the code
   that uses them. Migrations wait for PR 21: there's nothing to migrate before the release.
6. **Git sync.** `worklog sync`, as in `design.md`, Keeping it in git: one at a time behind a
   lock migrations share; commits made offline pushed later; a push only adds to the
   remote; a failure that lasts a day said at session start. Pushing is only on request
   (`--push`) until PR 17's check is there. One machine writes; bringing in what another
   pushed can come later, as a PR of its own.
7. **Calendar and date math.** As in `design.md`, Days and dates: the user's week, with each
   day's hours; the calendar, with holidays, time off, freezes, caution periods and key
   dates; kinds of day; lunch; `worklog dates`; the day the log is on, on the "Loaded"
   line, after midnight. How a day opens and closes comes with `daily-plan` and
   `daily-wrap`, deploy days with the cards' plans, and the date an investigation is due
   with `card-plan`.

## Phase 1: Stores

8. **Cards.** As in `design.md`, Cards: `worklog card`, with what happened to each card
   (added, started, blocked, paused, due, estimated, closed, reopened…), saved once and the
   rest worked out from it, so there's no ledger to keep in step and no checker; each
   card's working plan (planned start, proposed date, next steps, deploy day). Pace and
   the buffer get their starting values, as settings; the math needs card time (PR 16).
9. **Follow-ups.** As in `design.md`, Follow-ups: `worklog wait` for what someone else owes
   the user and `worklog action` for what the user does by a date, each with what happened
   to it saved like a card's; wait types, a table with their nudge timing; action items that
   repeat; a wait that can name its pull request, without reading GitHub; `worklog follow-ups`,
   what's due and what to do about it, with the reminder to look for an answer before nudging.
10. **Decisions, lessons, the track record and 1:1s.** As in `design.md`: `worklog decision`,
    `worklog lesson`, `worklog track-record` and `worklog one-on-one`. Decisions, each with who
    made it, what it was before and, optionally, when it ends; lessons, with a "general"
    flag, what changed because of each and where it's still to be shared; the track record,
    of what the user's work amounted to, its types a table (Delivered, Quality, Helping
    others, Initiative, Feedback, Misses); the 1:1 record.
11. **Reference data and project notes.** As in `design.md`: tables of people, projects,
    kinds of post, channels and meetings; a card's project, and who hears when its date
    moves; where a post goes; when a meeting's prep is due. The board's settings and
    `worklog board`, the last read of it (its read time, card changes recorded since added
    on reading, a fallback when the board is down, a reminder to read a card again before
    quoting it; a status the workflow doesn't have is kept and named). Project notes.

## Phase 2: Recording

12. **Message hook.** In Python, for the lock: time, session, folder, branch and kind
    (typed, task, agent), through `entries.add`, which skips ignored folders and obeys the
    recording switch; does nothing without a data folder; errors to a file. When nothing can
    be recorded, a folder that can't be written to included, the user is told on that
    message. A Stop hook records when Claude finished, and runs `worklog sync --if-due`
    without Claude waiting for it. Tests for every kind of prompt, a scheduled one included,
    and a timing test.
13. **Action hook.** Commits, PRs opened, marked ready and merged, reviews posted, card
    comments and moves, messages sent, deploys, from a table add-ons extend, covering both
    connector and plugin tool names, so the board read can show Claude's own card changes,
    and keep one made in another session while the board was being read. Before the first
    read there's nothing to add a change to.
    Fixtures are captured, cleaned hook payloads.
14. **Notes and cards.** `worklog log`; the card carried from the session's last
    `start`; the card from the branch name and from remembered branches.
15. **Session-start text and the logging skills.** Default, custom or off; in an ignored
    folder, that nothing is recorded there; the open cards; the branch-naming line; the
    "log when asked" line; a decision recorded with who made it, and only once the user has
    made it or passed it on as made; a notice when a migration is waiting; sent again after
    compaction. The `log` and `logging` skills. The first eval suite: what gets logged and
    what doesn't.
16. **Time and the day ledger.** Entries into tasks and time by the rules in `design.md`, a
    meeting's end included; scheduled prompts found from the transcript afterwards; `worklog
    time <date>`. The day ledger, written at the wrap and frozen: categories, the day,
    untracked, tag totals, off-hours, focus planned and done (how long without a switch
    counts as focus is a setting, an hour by default), time on what was planned at the time,
    a `reconstructed` flag and a short note. The idle limits are settings. Card time by work
    type (planned, scope, surprise, rework); pace as a plain 60-working-day average, and the
    buffer from closed cards (real ÷ agreed, 80th percentile), each starting from its
    setting until there's enough to go on.
17. **Data-folder commit check.** Before every push: gitleaks, nothing recorded from an
    ignored folder, and the ledger checks; a blocked push is recorded for the wrap.
    Syncs then push without being asked, so git must first be set to keep its log of the
    remote's branch: after 30 days it drops commits that were taken out.
18. **Import trial (outside this repo).** The author's history imported into a copy, to
    prove the stores hold real data before the skills are built on them. Fixes go into
    PRs 8–11.

## Phase 3: Admin

19. **`setup`.** The data folder, a git repository (local, or with a private remote;
    never public), with `format.json` and `recording.toml`; `WORKLOG_HOME` and access to the
    folder; "ask first" permission rules for writes;
    connectors and tools; the logging text, the ignored folders, auto-update; the main
    settings and standards, each shown with its default and asked about, with "accept
    all defaults". Safe to re-run, and picks up where it stopped. Add-ons add their own
    steps. `setup --remove` undoes what setup added to settings and leaves the data.
20. **`doctor`.** Health checks, hook errors, prompts of an unknown kind, overrides of
    defaults that have since changed, a custom logging text whose default changed,
    add-ons listed but missing, `other` growing, syncs that fail and the age of the oldest
    unpushed commit, a linked folder or a repository in the data folder, which git wouldn't
    keep, git older than 2.31, the calendar due for an update, and the plugin update check.
21. **`settings`, `migrate`.** Migrations, as in `design.md`, Changing the format, tested by
    stopping one at every step and running it again;
    `migrate` retries one that failed, or answers one that needs a decision.

## Phase 4: Daily loop

22. **Pull requests.** As in `design.md`, Pull requests: one place that reads GitHub, through
    `gh`. The user's open PRs, whose move each one is, and when to nudge; drafts, which are the
    user's own move; the reviews they owe, until the latest version is approved (a rebase isn't
    a new version); the state of a PR that a wait names. When GitHub can't be read, it says so
    rather than showing an empty list. Fixtures are captured, cleaned answers from `gh`.
23. **`daily-plan`.** Missed routines first (yesterday's plan, wrap, weekly wrap; an offer
    to record a missed 1:1 debrief); the calendar under the privacy rule; the schedule
    (timed items, clashes, what the day opens and closes with, the focus block; the reserve
    and the stretch list as settings); the board read compared with worklog's cards; the WIP
    limit and silent cards when those standards are on; paused cards, and for how long;
    deploy steps due; the follow-ups due; the user's PRs that need them (drafts to read or
    finish, feedback to answer, ones to merge), the nudges due on the rest, and the reviews
    they owe; meeting prep due. The command that saves a plan refuses an unknown category or
    a blank name.
24. **`daily-wrap`.** Planned vs. actual for the day, and what changed in the plan; the
    reserve against the unplanned work; the time line, and questions about gaps and sessions
    whose card isn't known, each with a best guess from the session, saved only once the
    user confirms it; the checkpoint (do the hours left, at today's pace plus waits, still
    fit before the due date? If not, hold or move); reviews given, including ones submitted
    by hand on GitHub, and reviews still owed; the user's own PRs, drafts included;
    decisions, waits and track-record lines filed, a decision replacing the one it
    overrides; card comment drafts; the ledgers; deploy steps and key dates due; Done and
    Tomorrow; tomorrow's prep and time off chained in; the close check; the off-hours
    addendum. Something already shared is corrected with a dated addendum, so nobody's copy
    changes silently.
25. **`daily-standup`.** What goes in: a line for each card worked on, saying what got done;
    other merged work; reviews given; the user's PRs that need a review, until they're
    approved; what's planned and what's blocked. A card or PR is linked when it's posted,
    which is only when asked. Exact wording and emojis are the user's own instructions, or
    an add-on's; replying to a team's bot is left to an add-on. Corrections to something
    already shared are dated addendums.
26. **`weekly-wrap`.** Shipped against due; dates moved with their notice; blockers and
    when they were raised; Claude's draft estimates against agreed hours; where card
    time went; the decisions review; key dates; the track record, checked per closed
    card; old drafts, and whether to delete them (how old is a setting, 14 days by
    default). Corrections to something already shared are dated addendums.

## Phase 5: Cards and the rest

27. **`card-plan`.** Card kind; Claude's draft estimate (low, likely, high from past card
    time) for the user to correct; pieces of about 5 days (a setting); investigation cards
    (time-boxed, due the working day after the time runs out, no buffer, findings become
    cards); tracking cards; no estimate when the start is more than 5 working days out (a
    setting); buffer and pace; the due date and the deploy day (a setting caps deploys
    outside working hours a week, off by default); one checkpoint; checklist rows by kind;
    the card's working plan; project notes read and written back; re-planning with the
    notice for a moved date. Standard: every card that's started has a due date, or says why
    it isn't known yet.
28. **`card-update`.** Status moves under the workflow; notes; blocked; at risk; a date
    passed without notice; closed; surprises; new bugs; a bug in the code a pending deploy
    ships (hold or go); whether a moved date was agreed, when that standard is on; prod
    bugs, with the first reply (a setting); a lesson, and an incident not closed until what
    it left behind is announced. Standards: a card that gets blocked is raised with whoever
    it affects the same day; work that turns out bigger than expected is re-estimated, and
    people told, the same day; a new bug gets its own card, unless it's in code still being
    written for this one; a bug in production that affected people gets a root-cause
    write-up within 3 working days; people hear before an agreed design changes. Corrections
    to something already shared are dated addendums.
29. **`meeting-prep`, `meeting-debrief`.** Sync prep, retro prep, 1:1 prep, a manager brief;
    the debrief's routing, decisions included, a new commitment becoming a standard on a
    yes, a follow-up message for asks not reached, proposed for the user to decide on;
    attendance as a count when its standard is on. Standards: something new to show means a
    demo at the next sync; go to the meetings you're expected at, or say ahead that you'll
    miss one.
30. **`time-off`.** Sized by length: the out-of-office set, the checklist, hand-off notes.
31. **`pr-review`.** Brought over from the author's PR review skill, made general: another
    person's PR, or the user's own branch or draft, whose findings stay in the chat. It never
    changes code. It uses the reviews owed from PR 22, and its drafts go in `drafts/` with the
    others. Where a team asks for reviews and answers them is left to an add-on.
32. **`create-pr`, `fix-findings` and the review check.** As in `design.md`, Pull requests.
    `create-pr` opens a draft, has it reviewed and fixed, and marks it ready when the user says
    so; opening drafts is a setting, on by default. `fix-findings` fixes or answers what a review
    found, from `pr-review`, a person or an automatic review; which automatic reviews to wait
    for is a setting. Standards, both off by default: a PR is reviewed before it's ready for
    others, with the hook that enforces it; every review comment is answered before a PR is
    merged. Needs PRs 12 and 13.
33. **`deploy-prep`, `deploy`.** Pre-flight questions; the four-part test plan (checks
    before filing, prod validation, the announcement gate, a rollback plan with a named
    trigger); deploy steps as a table, dated and shown in the plan and wrap; the launch
    checklist for a new service, also a table, so an add-on can add to it (logging, metrics,
    a dashboard with memory and CPU, actionable alerts, a runbook, a smoke test, repair
    paths, state that survives a restart, speed measured deployed), anything missing
    becoming a card or a testing step; the watch window, the release record and the
    announcement. Standards: refactors and cleanup aren't released with a feature someone is
    waiting for; a release is checked in production before it's announced.
34. **`report`.** Numbers (time by category and tag, cycle time, estimate vs. actual,
    card time by work type, date moves and their notice, the ones not agreed and silent
    cards when those standards are on, meeting load against focus time) or a written summary from the
    track record.
35. **Tagged releases in `claude-toolbox`** (that repo). `pin.sh` accepts
    `<name>--v<version>` tags.
36. **Release 0.1.0.** README with install, setup and uninstall; tag `worklog--v0.1.0`;
    the `claude-toolbox` entry.

## After 0.1.0, outside this repo

The author's own setup, in the order it's built. The details are in private notes, since
they're about the author's team; what they show the core can't do yet comes back here as a
PR.

### The team add-on, in its own private marketplace

- **Skeleton.** The plugin depending on worklog, its marketplace entry, and how an add-on is
  tried out before it's published. An add-on that changes another's rows works only when
  settings list the other one first; the skeleton documents that or the message says it.
- **How the team works.** Its card statuses with their gates, its own kinds of card and of
  day, its calendar (holidays, freezes, days for other projects), its channels, and its
  working agreement as standards, with the ones worklog ships that the team follows turned
  on.
- **Reviews and standups.** Where the team asks for them and answers, and its bots' posts.
- **Deploys.** The team's deploy steps and launch checklist, and when a change needs its
  resources checked first.
- **Change tickets.** Drafted from what will ship; filed, updated and closed only when asked;
  the action hook's matches for them.

### The author's own customizations

- The author's own settings, standards and instructions, moved over from the previous setup.

### Switchover

- The final import, with the script from PR 18.
- Worklog goes live on a Monday, and the previous hook and skills are turned off. For a week
  they can be turned back on. After that the old setup is a read-only archive.
