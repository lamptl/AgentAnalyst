#!/usr/bin/env bash
# Start the scraper workbench and open its browser, or forward other CLI commands.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_BIN=""
for candidate in \
  "$SCRIPT_DIR/.venv/bin/scraper-agent" \
  "$SCRIPT_DIR/../.venv/bin/scraper-agent" \
  "$SCRIPT_DIR/../analyst_agent/.venv/bin/scraper-agent"; do
  if [[ -x "$candidate" ]]; then
    VENV_BIN="$candidate"
    break
  fi
done

if [[ -z "$VENV_BIN" ]]; then
  printf 'Scraper CLI not found in local virtual environments.\nCreate a venv and install scraper_agent before starting (see README.md).\n' >&2
  exit 1
fi

# Resolve .env and relative output paths from the package directory.
cd "$SCRIPT_DIR"

if [[ $# -eq 0 ]]; then
  set -- serve
fi

if [[ "$1" == "serve" ]]; then
  # A later --no-open argument overrides this launcher default.
  set -- serve --open "${@:2}"
fi

exec "$VENV_BIN" "$@"
