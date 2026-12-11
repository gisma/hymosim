#!/usr/bin/env bash
# Daily Open-Meteo ICON-D2 retrieval for cron: requests every month from 2022-11-24 that is not
# yet final (first run: about one week until complete because of the free API limits; afterwards
# only the current month). Log: <data>/logs/open-meteo.log
#   cron: 35 2 * * * bash /path/to/burgwaldhydro-rebuild/analysis/data_acquisition/meteorology/open_meteo_daily.sh
set -u
if [ -n "${METEODOCK_ARCHIVE:-${BURGWALDHYDRO_METEO_ARCHIVE:-}}" ]; then
  exit 0
fi
cd "$(dirname "$0")/../../.."
data=${BURGWALDHYDRO_DATA:-$(realpath -m ../burgwaldhydro-data)}
mkdir -p "$data/logs"
{
  echo "== $(date -u +%FT%TZ)"
  BURGWALDHYDRO_DATA="$data" Rscript analysis/data_acquisition/retrieve.R open-meteo 2022-11-24 "$(date -u -d tomorrow +%F)"
} >> "$data/logs/open-meteo.log" 2>&1
