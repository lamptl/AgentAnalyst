#!/usr/bin/env zsh
# 1-Command Launcher for AI Data Analyst & Multi-Skill Workbench
set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_BIN="$SCRIPT_DIR/../scraper_agent/.venv/bin/analyst-agent"

if [ $# -eq 0 ]; then
  # Default 1-command action: start Web UI Workbench and open browser
  exec "$VENV_BIN" serve
else
  exec "$VENV_BIN" "$@"
fi
