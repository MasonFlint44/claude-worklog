# Changelog

## 0.0.11 — 2026-12-24

- Tables of `people`, `projects`, kinds of `posts`, `channels` and `meetings`, which an add-on
  can add to.
- A card can have a project. `worklog card` says who to tell when its date moves: whoever its
  project names, or the new `tell` setting.
- `worklog project` shows a project's people, channels, meetings and open cards, and keeps
  notes on it. `worklog channels` says where a kind of post goes, and `worklog meetings` what
  a meeting needs and when its prep is due.
- `worklog board` keeps the last read of the board, says how old it is, and adds any card
  changed or read again since. The `board`, `board_query` and `card_link` settings say where
  it is, what to ask it and how a card's link is written.

## 0.0.10 — 2026-12-24

- `worklog decision` keeps what was decided, by whom and why. A change takes the old one's place
  and keeps it below. One can end on a date, when a card is closed, or when something happens.
- `worklog lesson` keeps what was learned, from what, what changed because of it, and where it's
  still to be shared. A general one is a principle.
- `worklog track-record` keeps what your work amounted to, a line and a link each, by type. The
  types are the `track-record` table, which an add-on can add to.
- `worklog one-on-one` keeps what was said in each 1:1.

## 0.0.9 — 2026-12-24

- `worklog wait` keeps what someone else owes you: who, what it's for, where it was asked and
  what to do with the answer. When to nudge is worked out from the type of wait, in working
  days after the last ask or nudge. An earlier date can be set; a later one needs a reason. A
  question that isn't sent yet has a date to send it by.
- `worklog action` keeps what you do by a date. Moving one needs a reason. One that repeats,
  such as on the first working day of each month, gets its next date when it's done.
- `worklog follow-ups` lists what's due and what to do about it, starting with looking for an
  answer before anyone is nudged.
- The `wait-types` table, which an add-on can add to.

## 0.0.8 — 2026-12-21

- `worklog card` keeps what the board doesn't: when a card started, its estimate, its due date
  and why it moved, what blocked it, and the plan for it. Each thing that happened is saved
  once, with its reason, and where the card stands is worked out from that.
- The `agreed-dates` standard, off by default: a moved due date is agreed with whoever is owed
  it.
- The `card_hours` and `buffer` settings, where estimates start from, and a `number` type for
  settings.

## 0.0.7 — 2026-12-20

- The user's week (`tables/weekdays.toml`), with each day's hours, and a calendar
  (`tables/calendar.toml`) of holidays, time off, release freezes, caution periods and key
  dates. An add-on can bring its team's dates and its own kinds of day.
- `worklog dates`: what a date is, counting working days or days with card work, and the
  next day something can be released on. It says when the calendar may be missing holidays.
- The `lunch_starts` and `lunch_ends` settings.
- A new day starts at 4:00 AM by default, not 6:00, and only in the log, the plan and the
  wrap. Between midnight and then, skills are told which day that is. Entries from between
  4:00 and 6:00 now belong to their own date; `day_starts = "06:00"` keeps it as it was.
- The `after-hours` tag is now `off-hours`: it's also early mornings and days off.

## 0.0.6 — 2026-12-19

- `worklog sync` commits what changed in the data folder, and with `--push` pushes it. A push
  only ever adds to the remote: when it has commits that aren't here, or no longer has ones
  it had, nothing is pushed and worklog says what to do.
- The `sync_minutes` setting: how often changes are committed in the background, 10 minutes
  by default. Nothing syncs by itself yet.
- When syncing has failed for a day, worklog says so at session start, with the reason.

## 0.0.5 — 2026-12-19

- The data folder's format. `format.json` makes a folder a data folder, with a version for
  each kind of file; any other folder is left alone, and worklog says it isn't set up.
- An update never stops recording. While a session's version and the folder's differ, what
  it adds goes in `migrate/`, apart from files in another format, to be put back later.
- `recording.toml`: whether to record, and the folders never recorded. If it's missing or
  damaged, nothing is recorded, and worklog says so.
- Entries, one file per session per day, and day plans, which keep what they said at any
  time. `worklog plan` shows a day's plan and what changed. Nothing records in real sessions
  yet.
- The `day_starts` setting: work before 6:00 AM belongs to the day before.
- `jq` is no longer needed.

## 0.0.4 — 2026-12-19

- Settings and tables, each with defaults that an add-on and then the user can change: in
  the data folder, `settings.toml` and `tables/<table>.toml` hold only the changes. A
  mistake in one is reported, and the default stays (a list of skills or statuses is used
  as written). What may belong to an add-on that's off is shown by `worklog settings list`
  instead.
- The tables: standards, the card workflow, card kinds, time categories and tags.
- Skills get the standards that are on and apply to them. One starts on: an answer to
  "when" gives a date. The WIP limit, the silent-card limit and "cards only move forward"
  start off.
- `worklog settings list` and `worklog settings get`.
- The `addons` setting lists the add-ons to use. They're looked up once at session start,
  and their settings, table rows and skill instructions now count. `worklog addons` shows
  each one's folder, or that it's off.

## 0.0.3 — 2026-12-18

- The ground rules every skill will load, through `worklog guide <skill>`: draft and post
  only when asked, never make up a value or a time, and the like.
- In the data folder, `guides/ground-rules.md` replaces them, and `skills/<skill>.md` adds
  instructions to one skill.

## 0.0.2 — 2026-12-17

- The `worklog` command (`version`, `where`, `addons`), which finds a Python 3.11 or
  later and says so plainly when there's none. `WORKLOG_HOME` counts only as a full path
  to an existing folder, and `where` says what's wrong with it otherwise.
- A session-start hook: one line naming the data folder, on every kind of session
  start (new, resumed, cleared, compacted, forked), and nothing at all until a data
  folder exists. A hook that fails, even for want of a usable Python, logs the error for
  `doctor` and adds nothing, rather than failing in every session.
- Add-ons found through `claude plugin list`: on or off, and their current folder.
- The first eval case.

## 0.0.1 — 2026-12-17

- The repository: the plugin folder and its icon, the plan, the design decisions, the
  roadmap, CI, and the checks run before every push and before public text is posted;
  CI runs gitleaks too. The plugin does nothing yet.
