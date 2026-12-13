#!/bin/sh
# Local entry point: no network downloads or dependency installation.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec /usr/local/bin/python3 "$HERE/install.py" "$@"
