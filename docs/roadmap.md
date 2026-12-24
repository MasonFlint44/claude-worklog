# Roadmap

Left out of the first version on purpose, to come later.

- **Native Windows.** The launcher is a shell script and the data folder's lock is
  Unix-only; Windows without WSL needs both in another form, and CI on Windows.
- **More than one machine writing.** Today one machine writes to the data folder; two
  would conflict on the shared CSVs and settings when pushing.
- **Other tools.** Calendars other than Outlook, boards other than Jira, chat other than
  Slack, code hosts other than GitHub.
