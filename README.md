# worklog

A Claude Code plugin that keeps your work log for you.

> **Under construction.** Nothing here works yet. `docs/PLAN.md` is the build plan,
> one pull request at a time.

## What it will do

- **Record your sessions without being asked.** Hooks note when you work, in which
  session, folder and branch, and what got done through Claude: commits, PRs, reviews,
  card updates, messages sent. Claude adds a one-line note when something worth
  remembering happens: a decision, a finding, a changed date, a wait on someone.
- **Plan and wrap your day.** A day plan built from your calendar, cards and
  follow-ups; a wrap that turns the day's record into time by category, card notes,
  and what's next; a standup draft; a weekly wrap.
- **Keep cards honest.** Estimates with a buffer measured from your own history, due
  dates computed in working days, checkpoints, and the notice a moved date needs.
- **Keep everything yours.** Your data lives in a private folder (a git repository,
  local or with a private remote), apart from the plugin, so updates never touch it.
  Drafts are never posted without your say-so.

Teams can add their own rules, deploy steps and settings as an add-on plugin.

## Install

From version 0.1.0:

```
/plugin marketplace add MasonFlint44/claude-toolbox
/plugin install worklog@claude-toolbox
```

## Requirements

macOS, Linux or WSL; Python 3.11+, `git` 2.31+ and `gitleaks`; the Jira, Slack and
Outlook connectors. Native Windows is on the roadmap (`docs/roadmap.md`).

## Contributing

See `CLAUDE.md` for the layout and the checks, and `docs/PLAN.md` for what comes next.

## License

MIT
