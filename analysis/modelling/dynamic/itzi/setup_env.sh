#!/usr/bin/env bash
# Create a persistent environment with GRASS (>= 8.4, conda-forge) and Itzi 26.6 for the worker.
#   bash analysis/modelling/dynamic/itzi/setup_env.sh [target]      default: ~/.local/share/hymosim/itzi-env
# Needs internet access and conda, mamba or micromamba (or an explicitly configured HYMOSIM_TOOLS directory). Itzi: "Itzï requires GRASS GIS 8.4 or above"
# (https://github.com/ItziModel/itzi); the case manifests pin Itzi 26.6.
# Earlier pilot runs used a temporary environment under /tmp that did not survive a reboot.
set -euo pipefail
cd "$(dirname "$0")/../../../.."
TARGET=${1:-${XDG_DATA_HOME:-$HOME/.local/share}/hymosim/itzi-env}
TOOLS=${HYMOSIM_TOOLS:-${XDG_DATA_HOME:-$HOME/.local/share}/hymosim/tools}
for tool in micromamba mamba conda "$TOOLS/micromamba/bin/micromamba"; do
  if command -v "$tool" >/dev/null; then MANAGER=$tool; break; fi
done
if [ -z "${MANAGER:-}" ]; then
  echo "Neither micromamba, mamba nor conda found. Install one (e.g. Miniforge) and rerun." >&2
  exit 1
fi
if [ ! -x "$TARGET/bin/grass" ]; then
  # same recipe as the earlier temporary environment (its conda-meta/history): conda-forge only, GRASS 8.5
  ROOT=(); [ "$(basename "$MANAGER")" = micromamba ] && ROOT=(--root-prefix "$TOOLS/micromamba/root")
  "$MANAGER" create --yes "${ROOT[@]}" --prefix "$TARGET" --override-channels --channel conda-forge \
    "python=3.12" "grass=8.5" pip
fi
"$TARGET/bin/python" -m pip install "itzi==26.6"
echo "GRASS: $("$TARGET/bin/grass" --config version)"
echo "Itzi:  $("$TARGET/bin/itzi" version)"
echo "Environment ready: $TARGET; select it with the instance installer --itzi-env option."
