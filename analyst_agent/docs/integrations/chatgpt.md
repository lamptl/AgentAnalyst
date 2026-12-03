# Integrating `analyst-agent` with OpenAI Codex CLI & ChatGPT

> **Paths:** Use absolute paths. Replace `<PATH_TO_VENV>` with the virtual environment where `analyst-agent` is installed, and `<PATH_TO_ANALYST_REPO>` with the cloned `analyst_agent` directory.

> **API Key vs. 0-API-Key Mode (when signed in to Codex CLI with ChatGPT):**
> - **0-API-Key (Recommended):** Leave `OPENAI_API_KEY` unset. In `auto` (when no key is configured) or `deterministic_only` mode, `analyst-agent` executes 0-token data cleaning, statistics, Chart Power (`charts_dashboard.html`), Slide Deck (`slide_deck.html`), UI Prototype (`ui_prototype.html`), and Data Bug Doctor (`repaired_data.json`), returning structured JSON for **Codex CLI to interpret using your signed-in ChatGPT account**.
> - **Internal Analyst LLM:** Configure `OPENAI_API_KEY` (or `GEMINI_API_KEY` / local `Ollama`) in `analyst_agent/.env` or `config.toml` for internal LLM specialist execution.

---

## Option 1: Install as a Skill (`~/.codex/skills/`)

1. *(Optional, for internal LLM)* Configure `analyst_agent/.env`:
   ```env
   ANALYST_LLM_MODEL=openai/gpt-4o-mini
   OPENAI_API_KEY=your_openai_api_key_here
   ```
2. Run inside `analyst_agent/`:
   ```bash
   mkdir -p ~/.codex/skills
   ln -s "$(pwd)/skills/data-analyst-agent" ~/.codex/skills/data-analyst-agent
   ```

---

## Option 2: Install as an MCP Server (`~/.codex/config.toml`)

Add the following block to `~/.codex/config.toml` *(omit `[mcp_servers.data-analyst-agent.env]` for 0-API-Key mode)*:

```toml
[mcp_servers.data-analyst-agent]
command = "<PATH_TO_VENV>/bin/analyst-agent"
args = ["mcp"]

[mcp_servers.data-analyst-agent.env]
ANALYST_LLM_MODEL = "openai/gpt-4o-mini"
OPENAI_API_KEY = "your_openai_api_key_here"
```

---

## Option 3: Function Calling Schema & CLI for Custom ChatGPT Actions

Export the OpenAI-compatible Function Calling JSON Schema:
```bash
<PATH_TO_VENV>/bin/analyst-agent tool-schema
```

Or run the CLI directly from Codex terminal:
```bash
<PATH_TO_VENV>/bin/analyst-agent pipeline \
  --url "https://books.toscrape.com/" \
  --skills "executive_report,trend_analysis,chart_power,slide_deck_builder" \
  --max-pages 2 \
  --json
```

---

## Quick Verification
Restart Codex CLI and prompt:
> *"Use `data-analyst-agent` to run `chart_power`, `forecast_prediction` (with `scenario_metric="price_num"`), and `project_improver` on the scraped data in `scraper_agent/outputs`."*
