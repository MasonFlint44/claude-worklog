"""Entry point for bin/worklog, which has already checked for Python 3.11 or later."""

import sys

sys.stdout.reconfigure(encoding="utf-8")  # whatever the locale: guides aren't ASCII

try:
    from worklog.cli import main
except Exception as error:
    if sys.argv[1:2] == ["guide"]:  # a failure here would stop the skill that's loading
        print(f"worklog: couldn't load the ground rules: {type(error).__name__}: {error}")
        print("Tell the user, and stop here until it's fixed.")
        sys.exit(0)
    # Even a broken install mustn't fail a hook loudly in every session. cli.py's own
    # guard can't help when cli.py can't be loaded, so this logs the same way it does.
    if sys.argv[1:2] != ["hook"]:
        raise
    import os
    import time
    import traceback
    from pathlib import Path

    details = traceback.format_exc()
    print(f"worklog: couldn't load:\n{details}", file=sys.stderr)
    folder = os.environ.get("CLAUDE_PLUGIN_DATA")
    if folder:
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
            name = sys.argv[2] if len(sys.argv) > 2 else "unnamed"
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            with (Path(folder) / "hook-errors.log").open("a") as log:
                log.write(f"{stamp} {name} loader\n{details}\n")
        except OSError:
            pass
    sys.exit(0)

sys.exit(main(sys.argv[1:]))
