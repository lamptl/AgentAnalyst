# Integrating with Claude (Claude Desktop & Claude Code)

> **Path Convention:** Replace `<PATH_TO_REPO>` with the absolute path to your cloned `scraper_agent` directory (run `pwd` inside the repo). On Windows, use `<PATH_TO_REPO>\.venv\Scripts\scraper-agent.exe`.

> **API Key vs. 0-API-Key Mode:**
> - **0-API-Key:** Omit the `env` block (or pass `extract_mode: "markdown_only"`). `scraper-agent` returns Clean Markdown for **Claude to parse using your existing Claude subscription**.
> - **Internal Scraper LLM:** Provide `ANTHROPIC_API_KEY` and `SCRAPER_LLM_MODEL=anthropic/claude-3-5-sonnet-latest` for automated JSON extraction and CSS selector learning.

---

## 1. Claude Desktop

Open your Claude Desktop configuration file:
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

Add the following block *(omit `env` if using 0-API-Key `markdown_only` mode)*:

```json
{
  "mcpServers": {
    "web-scraper-agent": {
      "command": "<PATH_TO_REPO>/.venv/bin/scraper-agent",
      "args": ["mcp"],
      "env": {
        "SCRAPER_LLM_MODEL": "anthropic/claude-3-5-sonnet-latest",
        "ANTHROPIC_API_KEY": "your_anthropic_api_key_here"
      }
    }
  }
}
```

Restart Claude Desktop to expose `scrape_web_with_ai`, `list_auth_profiles`, and `delete_auth_profile`.

---

## 2. Claude Code (CLI)

### Option A: Add MCP Server via CLI
Run inside the repository root (`scraper_agent/`):

```bash
claude mcp add web-scraper-agent \
  -e SCRAPER_LLM_MODEL=anthropic/claude-3-5-sonnet-latest \
  -e ANTHROPIC_API_KEY=your_anthropic_api_key_here \
  -- "$(pwd)/.venv/bin/scraper-agent" mcp
```
*(Omit the `-e` flags if using 0-API-Key mode).*

### Option B: Install as a Skill
```bash
mkdir -p ~/.claude/skills
ln -s "$(pwd)/skills/web-scraper-agent" ~/.claude/skills/web-scraper-agent
```

---

## Quick Verification
Ask Claude Desktop or Claude Code:
> *"Use `scrape_web_with_ai` to scrape 2 pages from https://books.toscrape.com/ and extract book titles and prices."*
