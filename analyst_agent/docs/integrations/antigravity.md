# Integrating `analyst-agent` with Google Antigravity

> **Path Convention:** Replace `<PATH_TO_VENV>` with `/Users/lampt/Desktop/MyProject/Agent/scraper_agent/.venv` (or `<PATH_TO_ANALYST_REPO>/.venv` if using a dedicated venv) and `<PATH_TO_ANALYST_REPO>` with `/Users/lampt/Desktop/MyProject/Agent/analyst_agent`.

> **API Key vs. 0-API-Key Mode:**
> - **0-API-Key (Recommended for Skill/MCP):** Omit `GEMINI_API_KEY` (or pass `mode: "deterministic_only"`). `analyst-agent` runs 0-token mechanical cleaning, statistics, Chart Power (`charts_dashboard.html`), Slide Deck (`slide_deck.html`), UI Prototype (`ui_prototype.html`), and Data Bug Doctor (`repaired_data.json`), returning structured JSON so **Antigravity can synthesize deeper commentary with its own built-in model**.
> - **Internal Analyst LLM:** Provide `GEMINI_API_KEY` so `analyst-agent` runs its internal Stage 2 Coordinator and Stage 3 Specialists via LiteLLM directly.

---

## Option 1: Install as a Skill (Recommended)

1. *(Optional, for internal LLM)* Configure `GEMINI_API_KEY` in `analyst_agent/.env`:
   ```env
   ANALYST_LLM_MODEL=gemini/gemini-2.5-flash
   GEMINI_API_KEY=your_gemini_api_key_here
   ```
2. Run inside `analyst_agent/`:
   ```bash
   mkdir -p ~/.gemini/config/skills
   ln -s "$(pwd)/skills/data-analyst-agent" ~/.gemini/config/skills/data-analyst-agent
   ```

---

## Option 2: Install as an MCP Server (Native Tools)

Add `data-analyst-agent` to `~/.gemini/config/mcp_config.json` *(omit the `env` block if using `analyst_agent/.env` or 0-API-Key `deterministic_only` mode)*:

```json
{
  "mcpServers": {
    "data-analyst-agent": {
      "command": "<PATH_TO_VENV>/bin/analyst-agent",
      "args": ["mcp"],
      "env": {
        "ANALYST_LLM_MODEL": "gemini/gemini-2.5-flash",
        "GEMINI_API_KEY": "your_gemini_api_key_here"
      }
    }
  }
}
```

### Exposed MCP Tools
- `run_end_to_end_pipeline`: Scrapes target `urls` (and/or loads `existing_data_sources`), runs any combination of 12+ `skills`, compares with `reference_project_path`, verifies `_meta.source_url` citations, and exports reports.
- `analyze_scraped_data`: Runs multiple `skills` on existing `data.json`, `.csv`, `.jsonl`, or `.md` files.
- `list_data_skills`: Lists all 12+ built-in and custom skills.
- `create_custom_data_skill`: Creates and saves a new custom skill.
- `list_available_scrape_jobs`: Lists scraped datasets ready for analysis.

---

## Option 3: Direct CLI Invocation from Antigravity Chat

Antigravity can invoke the CLI directly with `--json`:

```bash
# Run multiple skills on an existing scraper_agent output
<PATH_TO_VENV>/bin/analyst-agent run \
  --source "../scraper_agent/outputs/<job_id>" \
  --skills "executive_report,trend_analysis,forecast_prediction,chart_power,data_bug_doctor,ui_ux_designer,project_improver,slide_deck_builder" \
  --ref-project "../scraper_agent" \
  --goal "Phân tích xu hướng, vẽ biểu đồ, làm slide, thiết kế UI và đề xuất cải tiến" \
  --json

# Or run End-to-End Task Manager Pipeline (Scrape + Multi-Skill Analyze)
<PATH_TO_VENV>/bin/analyst-agent pipeline \
  --url "https://books.toscrape.com/" \
  --skills "all" \
  --max-pages 2 \
  --json
```

---

## Verification & Example Prompts in Antigravity Chat
In a new Antigravity chat, try:
> *"Use `data-analyst-agent` to analyze the latest job in `scraper_agent/outputs` with `chart_power`, `slide_deck_builder`, `ui_ux_designer`, and `project_improver` against our `scraper_agent` repo."*
