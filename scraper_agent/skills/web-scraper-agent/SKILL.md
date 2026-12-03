---
name: web-scraper-agent
description: AI Web Browser Scraping Agent skill. Use when an AI agent or user wants to scrape structured data from websites (including JS-rendered SPAs, paginated lists, or login-walled sites) with configurable timeouts, page/item limits, HITL authentication, 0-API-key markdown/CSS modes, and multi-format reports.
---

# Web Scraper Agent Skill

Use this skill to delegate web scraping tasks to the `scraper-agent` CLI, MCP server, or REST API.

## Capabilities
- **0-API-Key Modes**: Supports `markdown_only` (returns clean Markdown so the host AI can extract directly using its own model) and `css` (CSS selector extraction), plus `auto` (falls back cleanly to `markdown_only` when no external LLM key is configured).
- **Multi-page & Pagination**: Supports `auto`, `url_pattern` (`?page={page}`), `click_selector`, and `infinite_scroll`, plus `max_pages`, `max_items`, and `page_numbers`.
- **Smart Authentication (HITL) & Multi-User**: Detects login walls, 401/403, 2FA, and CAPTCHAs; uses ephemeral job contexts and encrypted account snapshots; raw page cache is limited to unauthenticated `auth=none` jobs.
- **Comprehensive Reports**: Exports `data.json`, `data.csv`, `report.md`, and `report.html` with token/cost telemetry and screenshots.

## How to Invoke

Ensure the shared workspace virtual environment is activated or use `scraper_agent/.venv/bin/scraper-agent` from the workspace root (`python -m scraper_agent.cli` also works).

### Option 1: Non-interactive CLI (JSON output for Agents / `npx` wrappers)
```bash
# Host AI extracts from returned clean Markdown (0 external API key required):
scraper-agent run \
  --url "https://example.com/list" \
  --extract-mode markdown_only \
  --max-pages 5 \
  --timeout 300 \
  --json

# Or full internal LLM extraction (auto-falls back to markdown_only if no API key):
scraper-agent run \
  --url "https://example.com/list" \
  --prompt "Extract item title, price, and link" \
  --max-pages 5 \
  --json
```

### Option 2: Interactive Wizard (When human input or HITL login is needed)
```bash
scraper-agent wizard
```

### Option 3: REST + WebSocket API (For Chat UIs / Web integrations)
HTTP requires a local browser session or a configured bearer token; WebSocket and artifacts enforce the same principal. Private destinations require server-side approval. For SSO, explicitly approve additional trusted origins with `--auth-origin` / `auth_allowed_origins`.

Start server:
```bash
scraper-agent serve --port 8000
```
- `POST /api/jobs` with `CrawlJobRequest` JSON
- `GET /api/jobs/{job_id}` to poll status (`paused_auth` means ask user and `POST /api/jobs/{job_id}/auth/resume`)
- `GET /api/tools/schema` to fetch OpenAI/Gemini/MCP-compatible JSON tool schema.

### Option 4: MCP Server (JSON-RPC 2.0 over stdio)
```bash
scraper-agent mcp
```
Exposes `scrape_web_with_ai`, `list_auth_profiles`, and `delete_auth_profile`.
