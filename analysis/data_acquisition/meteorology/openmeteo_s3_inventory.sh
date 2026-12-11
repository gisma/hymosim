#!/usr/bin/env bash
# Inventory of one model in the Open-Meteo open-data bucket (s3://openmeteo, AWS Open Data,
# CC BY 4.0, no account needed): files and size per variable, total.
#   bash analysis/data_acquisition/meteorology/openmeteo_s3_inventory.sh [model]   (default dwd_icon_d2)
# Writes the full key list to openmeteo_<model>_keys.txt in the current directory.
set -euo pipefail
model=${1:-dwd_icon_d2}
base="https://openmeteo.s3.us-west-2.amazonaws.com/?list-type=2&prefix=data/$model/"
out="openmeteo_${model}_keys.txt"
: > "$out"
token=""
while :; do
  url="$base"
  [ -n "$token" ] && url="$url&continuation-token=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1], safe=""))' "$token")"
  page=$(curl -sf "$url")
  echo "$page" | grep -oE "<Key>[^<]+</Key><LastModified>[^<]+</LastModified><ETag>[^<]+</ETag><Size>[0-9]+" \
    | sed -E "s#<Key>data/$model/([^<]+)</Key><LastModified>([^<]+)</LastModified>.*<Size>([0-9]+)#\1 \3 \2#" >> "$out"
  token=$(echo "$page" | grep -oE "<NextContinuationToken>[^<]+" | sed 's/<NextContinuationToken>//' || true)
  [ -z "$token" ] && break
done
echo "$model: $(wc -l < "$out") files, list in $out"
awk '{split($1, p, "/"); v=p[1]; s[v]+=$2; n[v]++; t+=$2; if ($3 > last[v]) last[v]=$3}
     END {for (v in s) printf "%-34s %6d files %9.2f GB  last %s\n", v, n[v], s[v]/1e9, last[v];
          printf "TOTAL %.1f GB\n", t/1e9}' "$out" | sort
