"""Entry point for bin/worklog, which has already checked for Python 3.11 or later."""

import sys

from worklog.cli import main

sys.exit(main(sys.argv[1:]))
