# Changelog

## 0.0.2 — 2026-12-17

- The `worklog` command (`version`, `where`, `addons`), which finds a Python 3.11 or
  later and says so plainly when there's none.
- A session-start hook: one line naming the data folder, at start and after compaction,
  and nothing at all until a data folder exists.
- Add-ons record their folder for each session they're on in, for worklog to find.
- The first eval case.

## 0.0.1 — 2026-12-17

- The repository: the plugin folder and its icon, the plan, the design decisions, the
  roadmap, CI, and the checks run before every push and before public text is posted;
  CI runs gitleaks too. The plugin does nothing yet.
