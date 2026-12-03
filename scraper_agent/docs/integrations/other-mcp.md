# Integrating with Windsurf, Cline, Zed & Chatbots (REST / WebSocket)

> **Path Convention:** Replace `<PATH_TO_REPO>` with the absolute path to your cloned `scraper_agent` directory (run `pwd` inside the repo). On Windows, use `<PATH_TO_REPO>\.venv\Scripts\scraper-agent.exe`.

---

## 1. MCP Server Configuration (Windsurf, Cline, Zed, Antigravity CLI...)

Choose the `SCRAPER_LLM_MODEL` and environment variable matching your provider *(or omit `env` for **0-API-Key `markdown_only`** mode)*:

| Provider | `SCRAPER_LLM_MODEL` | Environment Variable |
| :--- | :--- | :--- |
| **Gemini** | `gemini/gemini-2.5-flash` | `GEMINI_API_KEY` |
| **OpenAI** | `openai/gpt-4o-mini` | `OPENAI_API_KEY` |
| **Anthropic** | `anthropic/claude-3-5-sonnet-latest` | `ANTHROPIC_API_KEY` |
| **Ollama (Local, 0 API Key)** | `ollama/llama3.1` | `OLLAMA_API_BASE` = `http://127.0.0.1:11434` |

```json
{
  "mcpServers": {
    "web-scraper-agent": {
      "command": "<PATH_TO_REPO>/.venv/bin/scraper-agent",
      "args": ["mcp"],
      "env": {
        "SCRAPER_LLM_MODEL": "<MODEL_NAME>",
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

## 2. Chatbot Integration (Web / Slack / Telegram via REST + WebSocket)

Ideal for custom AI chatbots that need **Human-in-the-Loop (HITL) Auth** inside the chat flow or **Multi-User parallel runs** (`auth.profile_name`):

1. Start the API server:
   ```bash
   scraper-agent serve --port 8000
   ```
2. **Authenticate:** Open `/` locally and retain the session cookie, or configure a token and send `Authorization: Bearer <token>`. WebSockets and downloads use the same principal. Separate named tokens have separate profiles and job access. Private crawl destinations require server-side network approval; see the package README.
3. **Create a job:** `POST http://127.0.0.1:8000/api/jobs` (see schema at `GET /api/tools/schema` or `http://127.0.0.1:8000/docs`).
4. **Stream live progress:** Connect to `ws://127.0.0.1:8000/ws/jobs/{job_id}`.
5. **Handle mid-crawl auth:** When an `auth_challenge` event arrives, prompt the user in chat and submit `POST /api/jobs/{job_id}/auth/resume`.
