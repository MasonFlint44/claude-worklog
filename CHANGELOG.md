# Changelog

## 0.0.3 — 2026-12-18

- The ground rules every skill will load, through `worklog guide <skill>`: draft and post
  only when asked, never make up a value or a time, and the like.
- `guides/ground-rules.md` in the data folder or an add-on replaces them, and
  `skills/<skill>.md` adds instructions to one skill.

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
