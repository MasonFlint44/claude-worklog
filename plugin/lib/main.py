"""Entry point for bin/worklog, which has already checked for Python 3.11 or later."""

import sys

try:
    from worklog.cli import main
except Exception:
    # Even a broken install mustn't fail a hook loudly in every session; cli.py's own
    # guard can't help when cli.py can't be loaded.
    if sys.argv[1:2] == ["hook"]:
        import traceback

        print(f"worklog: couldn't load:\n{traceback.format_exc()}", file=sys.stderr)
        sys.exit(0)
    raise

sys.exit(main(sys.argv[1:]))
