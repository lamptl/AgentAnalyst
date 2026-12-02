# Integrating `analyst-agent` with Cursor

> **Paths:** Use absolute paths. Replace `<PATH_TO_VENV>` with the virtual environment where `analyst-agent` is installed, and `<PATH_TO_ANALYST_REPO>` with the cloned `analyst_agent` directory.

> **API Key vs. 0-API-Key Mode:**
> - **0-API-Key:** Omit the `env` block (or call tools with `mode: "deterministic_only"`) to run 0-token mechanical cleaning, statistics, Chart Power (`charts_dashboard.html`), Slide Deck (`slide_deck.html`), UI Prototype (`ui_prototype.html`), and Data Bug Doctor (`repaired_data.json`) directly for Cursor.
> - **Internal Analyst LLM:** Configure `ANALYST_LLM_MODEL` and the matching provider key:
>   - **OpenAI:** `"ANALYST_LLM_MODEL": "openai/gpt-4o-mini"`, `"OPENAI_API_KEY": "..."`
>   - **Anthropic:** `"ANALYST_LLM_MODEL": "anthropic/claude-3-5-sonnet-latest"`, `"ANTHROPIC_API_KEY": "..."`
>   - **Gemini:** `"ANALYST_LLM_MODEL": "gemini/gemini-2.5-flash"`, `"GEMINI_API_KEY": "..."`
>   - **Ollama (Local, 0 API Key):** `"ANALYST_LLM_MODEL": "ollama/llama3.1"`, `"OLLAMA_API_BASE": "http://127.0.0.1:11434"`

---

## Option 1: Direct MCP Server Configuration (Recommended)

Create or edit `.cursor/mcp.json` (project-scoped) or `~/.cursor/mcp.json` (global):

```json
{
  "mcpServers": {
    "data-analyst-agent": {
      "command": "<PATH_TO_VENV>/bin/analyst-agent",
      "args": ["mcp"],
      "env": {
        "ANALYST_LLM_MODEL": "openai/gpt-4o-mini",
        "OPENAI_API_KEY": "your_openai_api_key_here"
      }
    }
  }
}
```

## Option 2: Via `npx` Wrapper

```json
{
  "mcpServers": {
    "data-analyst-agent": {
      "command": "npx",
      "args": [
        "--yes",
        "--prefix",
        "<PATH_TO_ANALYST_REPO>/npx_wrapper",
        "analyst-agent-npx",
        "mcp"
      ],
      "env": {
        "ANALYST_LLM_MODEL": "openai/gpt-4o-mini",
        "OPENAI_API_KEY": "your_openai_api_key_here"
      }
    }
  }
}
```

## Option 3: CLI Usage in Cursor Terminal / Agent Mode

```bash
# List all 13 skills
<PATH_TO_VENV>/bin/analyst-agent skills

# Run selected skills on a dataset and return JSON
<PATH_TO_VENV>/bin/analyst-agent run \
  --source "<PATH_TO_DATA_JSON_OR_CSV>" \
  --skills "executive_report,trend_analysis,chart_power,slide_deck_builder,project_improver" \
  --ref-project "." \
  --json
```

---

## Activation & Verification
1. Open **Cursor Settings -> Features -> MCP Servers** and click **Refresh** next to `data-analyst-agent`.
2. Verify the green indicator and 7 available tools: `run_end_to_end_pipeline`, `analyze_scraped_data`, `list_data_skills`, `create_custom_data_skill`, `list_available_scrape_jobs`, `preview_repair_draft`, `apply_repair_draft`.
3. Test in Composer/Chat: *"Use `run_end_to_end_pipeline` to scrape https://books.toscrape.com/ (2 pages) and run `chart_power`, `slide_deck_builder`, and `trend_analysis`."*
