#!/usr/bin/env bash
# Start the scraper workbench, or forward arguments to its CLI.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_BIN="$SCRIPT_DIR/.venv/bin/scraper-agent"

if [[ ! -x "$VENV_BIN" ]]; then
  printf 'Scraper CLI not found: %s\nCreate .venv and install scraper_agent before starting.\n' "$VENV_BIN" >&2
  exit 1
fi

# Resolve .env and relative output paths from the package directory.
cd "$SCRIPT_DIR"

if [[ $# -eq 0 ]]; then
  set -- serve
fi

exec "$VENV_BIN" "$@"
