#!/usr/bin/env bash
# Compatibility entry point: collection belongs to the independently configured MeteoDock.
# Retire old HyMoSim collection schedules; do not create a replacement collector here.
set -euo pipefail
printf '%s\n' 'Open-Meteo acquisition is not provided by HyMoSim; configure an upstream source in MeteoDock.' >&2
exit 0
