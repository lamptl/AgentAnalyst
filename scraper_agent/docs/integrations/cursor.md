# Integrating with Cursor

> **Path Convention:** Replace `<PATH_TO_REPO>` with the absolute path to your cloned `scraper_agent` directory (run `pwd` inside the repo). On Windows, use `<PATH_TO_REPO>\.venv\Scripts\scraper-agent.exe`.

> **API Key vs. 0-API-Key Mode:**
> - **0-API-Key:** Omit the `env` block (or call the tool with `extract_mode: "markdown_only"`) to return Clean Markdown directly to Cursor.
> - **Internal Scraper LLM:** Configure `SCRAPER_LLM_MODEL` and the matching provider key:
>   - **OpenAI:** `"SCRAPER_LLM_MODEL": "openai/gpt-4o-mini"`, `"OPENAI_API_KEY": "..."`
>   - **Anthropic:** `"SCRAPER_LLM_MODEL": "anthropic/claude-3-5-sonnet-latest"`, `"ANTHROPIC_API_KEY": "..."`
>   - **Gemini:** `"SCRAPER_LLM_MODEL": "gemini/gemini-2.5-flash"`, `"GEMINI_API_KEY": "..."`
>   - **Ollama (Local, 0 API Key):** `"SCRAPER_LLM_MODEL": "ollama/llama3.1"`, `"OLLAMA_API_BASE": "http://127.0.0.1:11434"`

---

## Option 1: Direct MCP Server Configuration (Recommended)

Create or edit `.cursor/mcp.json` (project-scoped) or `~/.cursor/mcp.json` (global):

```json
{
  "mcpServers": {
    "web-scraper-agent": {
      "command": "<PATH_TO_REPO>/.venv/bin/scraper-agent",
      "args": ["mcp"],
      "env": {
        "SCRAPER_LLM_MODEL": "openai/gpt-4o-mini",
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
    "web-scraper-agent": {
      "command": "npx",
      "args": [
        "--yes",
        "--prefix",
        "<PATH_TO_REPO>/npx_wrapper",
        "web-scraper-agent",
        "mcp"
      ],
      "env": {
        "SCRAPER_LLM_MODEL": "openai/gpt-4o-mini",
        "OPENAI_API_KEY": "your_openai_api_key_here"
      }
    }
  }
}
```

---

## Activation & Verification
1. Open **Cursor Settings -> Features -> MCP Servers** and click **Refresh** next to `web-scraper-agent`.
2. Verify the green indicator and 3 available tools: `scrape_web_with_ai`, `list_auth_profiles`, `delete_auth_profile`.
3. Test in Composer/Chat: *"Use `scrape_web_with_ai` to scrape 2 pages from https://books.toscrape.com/ and extract titles and prices."*
