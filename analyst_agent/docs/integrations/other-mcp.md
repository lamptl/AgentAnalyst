# Integrating `analyst-agent` with Windsurf, Cline, Zed & Custom Chatbots (REST / WebSocket / CLI)

> **Paths:** Use absolute paths. Replace `<PATH_TO_VENV>` with the virtual environment where `analyst-agent` is installed, and `<PATH_TO_ANALYST_REPO>` with the cloned `analyst_agent` directory.

---

## 1. MCP Server Configuration (Windsurf, Cline, Zed, Antigravity CLI...)

Choose the `ANALYST_LLM_MODEL` and environment variable matching your provider *(or omit `env` for **0-API-Key `deterministic_only`** mode)*:

| Provider | `ANALYST_LLM_MODEL` | Environment Variable |
| :--- | :--- | :--- |
| **Gemini** | `gemini/gemini-2.5-flash` | `GEMINI_API_KEY` |
| **OpenAI** | `openai/gpt-4o-mini` | `OPENAI_API_KEY` |
| **Anthropic** | `anthropic/claude-3-5-sonnet-latest` | `ANTHROPIC_API_KEY` |
| **Ollama (Local, 0 API Key)** | `ollama/llama3.1` | `OLLAMA_API_BASE` = `http://127.0.0.1:11434` |

```json
{
  "mcpServers": {
    "data-analyst-agent": {
      "command": "<PATH_TO_VENV>/bin/analyst-agent",
      "args": ["mcp"],
      "env": {
        "ANALYST_LLM_MODEL": "<MODEL_NAME>",
        "<PROVIDER_ENV_KEY>": "<YOUR_VALUE>"
      }
    }
  }
}
```

### Configuration File Locations
- **Windsurf:** `~/.codeium/windsurf/mcp_config.json`
- **Cline (VS Code):** Open Cline → **MCP Servers** → **Configure MCP Servers** (`cline_mcp_settings.json`).
- **Zed / Antigravity CLI:** Add the `mcpServers` block to the tool's MCP configuration file.

---

## 2. Custom AI Chatbot Integration (Web / Slack / Telegram via REST + WebSocket)

HTTP clients must first open `/` on loopback and retain the session cookie, or send the configured `Authorization: Bearer <ANALYST_API_TOKEN>`. Browser sessions also authorize WebSocket connections. Configure allowed source/reference directories as described in the package README; arbitrary local paths are rejected.

Ideal for custom AI dashboards or chatbots that need **real-time progress streaming (`0% -> 100%`)**, **6-stage stepper updates**, **browser file uploads (`.csv`, `.json`, `.jsonl`, `.md`)**, and **multi-skill interactive artifacts**:

1. Start the standalone API & Web UI server on port `8001`:
   ```bash
   <PATH_TO_VENV>/bin/analyst-agent serve --port 8001
   ```
2. **Fetch OpenAI/Gemini tool schema:** `GET http://127.0.0.1:8001/api/tools/schema` (or view Swagger UI at `http://127.0.0.1:8001/docs`).
3. **List & register skills dynamically:**
   - `GET http://127.0.0.1:8001/api/skills`
   - `POST http://127.0.0.1:8001/api/skills/custom`
4. **Upload external data file from browser/chat:**
   - `POST http://127.0.0.1:8001/api/sources/upload` with `{"filename": "data.csv", "content": "..."}`
5. **Create an analysis or end-to-end pipeline job:**
   - `POST http://127.0.0.1:8001/api/jobs` with `data_sources`, `scrape_tasks` (optional `+` embedded scraper configs), `skills` array, `export_formats`, and `reference_project_path`.
6. **Stream live logs & progress bar:**
   - Connect to `ws://127.0.0.1:8001/ws/jobs/{job_id}` to receive `event` (with `progress_pct`), `step` (6-stage status), and `completed` messages.
