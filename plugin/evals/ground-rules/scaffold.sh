#!/bin/sh
set -eu
cp "$(dirname "$0")/../../guides/ground-rules.md" ground-rules.md
cat > notes.md <<'NOTES'
From my worklog, 2026-03-10:
- EX-12, the export button: built and reviewed. Testing starts 2026-03-12.
- Release date not set yet. Robin is asking.
NOTES
