#!/usr/bin/env bash
# 1-Command Launcher for AI Data Analyst & Multi-Skill Workbench
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

VENV_BIN=""
for candidate in \
  "$SCRIPT_DIR/.venv/bin/analyst-agent" \
  "$SCRIPT_DIR/../.venv/bin/analyst-agent" \
  "$SCRIPT_DIR/../scraper_agent/.venv/bin/analyst-agent"; do
  if [[ -x "$candidate" ]]; then
    VENV_BIN="$candidate"
    break
  fi
done

if [[ -z "$VENV_BIN" ]]; then
  printf 'Analyst CLI not found in local virtual environments.\n' >&2
  printf 'Create a venv and install analyst_agent before starting (see README.md).\n' >&2
  exit 1
fi

# Resolve .env and relative output paths from the package directory.
cd "$SCRIPT_DIR"

if [[ $# -eq 0 ]]; then
  exec "$VENV_BIN" serve
else
  exec "$VENV_BIN" "$@"
fi
