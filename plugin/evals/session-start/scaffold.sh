#!/bin/sh
set -eu
python3 "$(dirname "$0")/../../../scripts/sample_data.py" "$HOME/.local/share/worklog"
