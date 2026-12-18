# Roadmap

Left out of the first version on purpose, to come later.

- **Native Windows.** The hooks are shell scripts using `jq`; Windows without WSL needs
  them in another form, and CI on Windows.
- **More than one machine writing.** Today one machine writes to the data folder; two
  would conflict on the shared CSVs and settings when pushing.
- **Other tools.** Calendars other than Outlook, boards other than Jira, chat other than
  Slack.
