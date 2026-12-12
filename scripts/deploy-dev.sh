#!/usr/bin/env bash
# Legacy live installer intentionally quarantined: issue #7.
set -euo pipefail
cat >&2 <<'MESSAGE'
Live deployment is disabled: the old helper deleted installed plugin directories
and suppressed service failures. No connection, file copy or restart was attempted.
Use scripts/release.py build/verify/plan for read-only release preparation.
See docs/DEPLOYMENT.md for the remaining backup, lint and rollback gates.
MESSAGE
exit 2
