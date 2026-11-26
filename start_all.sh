#!/usr/bin/env zsh
# 1-Command Launcher for BOTH Web Scraper Agent (port 8000) & Data Analyst Workbench (port 8001)
set -e
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$ROOT_DIR/scraper_agent/.venv/bin"

echo "Starting Web Scraper Agent on http://127.0.0.1:8000 ..."
"$VENV_DIR/scraper-agent" serve --port 8000 &
SCRAPER_PID=$!

echo "Starting Data Analyst & Multi-Skill Workbench on http://127.0.0.1:8001 ..."
"$VENV_DIR/analyst-agent" serve --port 8001 &
ANALYST_PID=$!

trap "kill $SCRAPER_PID $ANALYST_PID 2>/dev/null || true" INT TERM EXIT
wait
