# Integrating `analyst-agent` with Claude (Claude Desktop & Claude Code)

> **Paths:** Use absolute paths. Replace `<PATH_TO_VENV>` with the virtual environment where `analyst-agent` is installed, and `<PATH_TO_ANALYST_REPO>` with the cloned `analyst_agent` directory.

> **API Key vs. 0-API-Key Mode:**
> - **0-API-Key:** Omit the `env` block (or pass `mode: "deterministic_only"`). `analyst-agent` executes 0-token cleaning, statistical profiling, Chart Power (`charts_dashboard.html`), Slide Deck (`slide_deck.html`), UI Prototype (`ui_prototype.html`), and Data Bug Doctor (`repaired_data.json`), returning structured JSON for **Claude to analyze using your existing Claude subscription**.
> - **Internal Analyst LLM:** Provide `ANTHROPIC_API_KEY` and `ANALYST_LLM_MODEL=anthropic/claude-3-5-sonnet-latest` for automated internal LLM specialist runs.

---

## 1. Claude Desktop (MCP Server)

Open your Claude Desktop configuration file:
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

Add the following block *(omit `env` if using 0-API-Key `deterministic_only` mode)*:

```json
{
  "mcpServers": {
    "data-analyst-agent": {
      "command": "<PATH_TO_VENV>/bin/analyst-agent",
      "args": ["mcp"],
      "env": {
        "ANALYST_LLM_MODEL": "anthropic/claude-3-5-sonnet-latest",
        "ANTHROPIC_API_KEY": "your_anthropic_api_key_here"
      }
    }
  }
}
```

Restart Claude Desktop to expose `run_end_to_end_pipeline`, `analyze_scraped_data`, `list_data_skills`, `create_custom_data_skill`, `list_available_scrape_jobs`, `preview_repair_draft`, and `apply_repair_draft`.

---

## 2. Claude Code (CLI & Skill)

### Option A: Add MCP Server via CLI
Run inside `analyst_agent/`:

```bash
claude mcp add data-analyst-agent \
  -e ANALYST_LLM_MODEL=anthropic/claude-3-5-sonnet-latest \
  -e ANTHROPIC_API_KEY=your_anthropic_api_key_here \
  -- "<PATH_TO_VENV>/bin/analyst-agent" mcp
```
*(Omit the `-e` flags if using 0-API-Key mode).*

### Option B: Install as a Claude Skill
```bash
mkdir -p ~/.claude/skills
ln -s "<PATH_TO_ANALYST_REPO>/skills/data-analyst-agent" ~/.claude/skills/data-analyst-agent
```

### Option C: Direct CLI Invocation
```bash
<PATH_TO_VENV>/bin/analyst-agent run \
  --source "../scraper_agent/outputs/<job_id>" \
  --skills "all" \
  --ref-project "." \
  --json
```

---

## Quick Verification
Ask Claude Desktop or Claude Code:
> *"Use `list_available_scrape_jobs` and then call `analyze_scraped_data` with `chart_power`, `forecast_prediction` (`scenario_metric: "price_num"`), `slide_deck_builder`, and `project_improver`."*
