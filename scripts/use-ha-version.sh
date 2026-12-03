#!/usr/bin/env bash
# Point the uv environment at one supported Home Assistant series.
#
#   scripts/use-ha-version.sh 2026.11     # then: uv run --no-sync pytest
#
# Supported series are the latest three monthly releases. When a new
# monthly release ships, add it here, drop the oldest, and update
# hacs.json, the CI matrix, and README.md (see RELEASING.md).
set -euo pipefail

series="${1:?usage: $0 <2026.10|2026.11|2026.12|dev>}"
remove=()
case "$series" in
  2026.12) install=("pytest-homeassistant==2026.12.0") ;;
  2026.11) install=("pytest-homeassistant==2026.11.3") ;;
  2026.10)
    # pytest-homeassistant starts at 2026.11; 2026.10 uses its predecessor.
    remove=("pytest-homeassistant")
    install=("pytest-homeassistant-custom-component==0.13.375")
    ;;
  dev)
    core="git+https://github.com/home-assistant/core@dev"
    install=(
      "homeassistant @ ${core}"
      "pytest-homeassistant @ ${core}#subdirectory=packages/pytest-homeassistant"
    )
    ;;
  *)
    echo "unsupported series: $series" >&2
    exit 2
    ;;
esac

uv sync --frozen
# `uv pip` ignores UV_PROJECT_ENVIRONMENT; aim it at the synced environment.
env_python="$(uv run --no-sync python -c 'import sys; print(sys.executable)')"
if ((${#remove[@]})); then
  uv pip uninstall --python "$env_python" "${remove[@]}"
fi
uv pip install --python "$env_python" "${install[@]}"
uv run --no-sync python -c \
  'import homeassistant.const as c; print("Home Assistant", c.__version__)'
