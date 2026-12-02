#!/usr/bin/env bash
# 1-Command Launcher for BOTH Web Scraper Agent (port 8000) & Data Analyst Workbench (port 8001)
set -euo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

find_bin() {
  local name="$1"
  shift
  for candidate in "$@"; do
    if [[ -x "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

SCRAPER_BIN="$(find_bin scraper-agent \
  "$ROOT_DIR/.venv/bin/scraper-agent" \
  "$ROOT_DIR/scraper_agent/.venv/bin/scraper-agent" \
  "$ROOT_DIR/analyst_agent/.venv/bin/scraper-agent" || true)"

ANALYST_BIN="$(find_bin analyst-agent \
  "$ROOT_DIR/.venv/bin/analyst-agent" \
  "$ROOT_DIR/analyst_agent/.venv/bin/analyst-agent" \
  "$ROOT_DIR/scraper_agent/.venv/bin/analyst-agent" || true)"

if [[ -z "$SCRAPER_BIN" || -z "$ANALYST_BIN" ]]; then
  printf 'Missing installed agent binaries in local virtual environments.\n' >&2
  printf 'Install workspace packages first:\n' >&2
  printf '  python3 -m venv scraper_agent/.venv\n' >&2
  printf '  ./scraper_agent/.venv/bin/pip install -e "./agent_ai" -e "./scraper_agent[dev]" -e "./analyst_agent[dev]"\n' >&2
  exit 1
fi

echo "Starting Web Scraper Agent on http://127.0.0.1:8000 ..."
(cd "$ROOT_DIR/scraper_agent" && exec "$SCRAPER_BIN" serve --open --port 8000) &
SCRAPER_PID=$!

echo "Starting Data Analyst & Multi-Skill Workbench on http://127.0.0.1:8001 ..."
(cd "$ROOT_DIR/analyst_agent" && exec "$ANALYST_BIN" serve --open --port 8001) &
ANALYST_PID=$!

cleanup() {
  trap - EXIT INT TERM
  kill "$SCRAPER_PID" "$ANALYST_PID" 2>/dev/null || true
  wait "$SCRAPER_PID" 2>/dev/null || true
  wait "$ANALYST_PID" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# macOS ships Bash 3, which has no wait -n. Stop the other host as soon as
# either process exits (including a port conflict), then reap both children.
while kill -0 "$SCRAPER_PID" 2>/dev/null && kill -0 "$ANALYST_PID" 2>/dev/null; do
  sleep 0.2
done
if ! kill -0 "$SCRAPER_PID" 2>/dev/null; then
  wait "$SCRAPER_PID"
else
  wait "$ANALYST_PID"
fi
