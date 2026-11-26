# Integrating with Google Antigravity

> **Path Convention:** Replace `<PATH_TO_REPO>` with the absolute path to your cloned `scraper_agent` directory (run `pwd` inside the repo). On Windows, use `<PATH_TO_REPO>\.venv\Scripts\scraper-agent.exe`.

> **API Key vs. 0-API-Key Mode:**
> - **0-API-Key (Recommended for Skill/MCP):** Omit `GEMINI_API_KEY` (or pass `extract_mode: "markdown_only"`). `scraper-agent` returns Clean Markdown so **Antigravity extracts the data using its own built-in model**.
> - **Internal Scraper LLM:** Provide `GEMINI_API_KEY` so `scraper-agent` performs JSON extraction and learns CSS selectors for pages 2..N directly.

---

## Option 1: Install as a Skill (Recommended)

1. *(Optional, for internal LLM)* Configure `GEMINI_API_KEY` in `.env`:
   ```env
   SCRAPER_LLM_MODEL=gemini/gemini-2.5-flash
   GEMINI_API_KEY=your_gemini_api_key_here
   ```
2. Run inside the repository root (`scraper_agent/`):
   ```bash
   mkdir -p ~/.gemini/config/skills
   ln -s "$(pwd)/skills/web-scraper-agent" ~/.gemini/config/skills/web-scraper-agent
   ```

---

## Option 2: Install as an MCP Server (Native Tools)

Add the following entry to `~/.gemini/config/mcp_config.json` *(omit the `env` block if using `.env` or 0-API-Key `markdown_only` mode)*:

```json
{
  "mcpServers": {
    "web-scraper-agent": {
      "command": "<PATH_TO_REPO>/.venv/bin/scraper-agent",
      "args": ["mcp"],
      "env": {
        "SCRAPER_LLM_MODEL": "gemini/gemini-2.5-flash",
        "GEMINI_API_KEY": "your_gemini_api_key_here"
      }
    }
  }
}
```

---

## Verification & Usage
In a new Antigravity chat, try:
> *"Use web-scraper-agent to scrape 2 pages from https://books.toscrape.com/ and extract book titles and prices."*

For sites requiring manual login or CAPTCHA on the first visit, run `scraper-agent wizard` once (choose `interactive`) to save an encrypted session in `~/.scraper_agent/profiles/`. Subsequent Antigravity runs will reuse that session automatically.
