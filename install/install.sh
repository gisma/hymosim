#!/usr/bin/env bash
# Run from a checkout on the destination Linux machine.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 -B -m install.manage "$@"
