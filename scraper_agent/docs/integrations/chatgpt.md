# Integrating with OpenAI Codex CLI

> **Path Convention:** Replace `<PATH_TO_REPO>` with the absolute path to your cloned `scraper_agent` directory (run `pwd` inside the repo). On Windows, use `<PATH_TO_REPO>\.venv\Scripts\scraper-agent.exe`.

> **API Key vs. 0-API-Key Mode (when signed in to Codex CLI with ChatGPT):**
> - **0-API-Key (Recommended):** Leave `OPENAI_API_KEY` unset. In `auto` (when no key is configured) or `markdown_only` mode, `scraper-agent` returns clean Markdown for **Codex CLI to parse using your signed-in ChatGPT account**.
> - **Internal Scraper LLM:** Configure `OPENAI_API_KEY` (or `GEMINI_API_KEY` / local `Ollama`) in `.env` or `config.toml` for standalone JSON extraction and CSS selector learning.

---

## Option 1: Install as a Skill (`~/.codex/skills/`)

1. *(Optional, for internal LLM)* Configure `.env` in the repository root:
   ```env
   SCRAPER_LLM_MODEL=openai/gpt-4o-mini
   OPENAI_API_KEY=your_openai_api_key_here
   ```
2. Run inside the repository root (`scraper_agent/`):
   ```bash
   mkdir -p ~/.codex/skills
   ln -s "$(pwd)/skills/web-scraper-agent" ~/.codex/skills/web-scraper-agent
   ```

---

## Option 2: Install as an MCP Server (`~/.codex/config.toml`)

Add the following block to `~/.codex/config.toml` *(omit `[mcp_servers.web-scraper-agent.env]` for 0-API-Key mode)*:

```toml
[mcp_servers.web-scraper-agent]
command = "<PATH_TO_REPO>/.venv/bin/scraper-agent"
args = ["mcp"]

[mcp_servers.web-scraper-agent.env]
SCRAPER_LLM_MODEL = "openai/gpt-4o-mini"
OPENAI_API_KEY = "your_openai_api_key_here"
```

---

## Quick Verification
Restart Codex CLI and prompt:
> *"Use web-scraper-agent to scrape 2 pages from https://books.toscrape.com/ and extract book titles and prices."*

For sites requiring manual login or CAPTCHA on the first visit, run `scraper-agent wizard` once (choose `interactive`) to save an encrypted session in `~/.scraper_agent/profiles/`.
