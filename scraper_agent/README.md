# AI Web Browser Scraping Agent (`scraper-agent`)

An AI-powered browser scraping agent built with **Playwright + LiteLLM** (supporting Gemini, OpenAI, Anthropic, Ollama, and **0-API-Key** extraction modes), inspired by the architectures of `browser-use`, `skyvern`, `crawl4ai`, `Scrapegraph-ai`, and `firecrawl`.

---

## Key Features

- **Flexible URL Input**: Supports single or multiple seed URLs with automatic deduplication.
- **Multi-Layer Authentication & Human-in-the-Loop (HITL)**:
  - Automatically detects HTTP `401/403`, `/login` redirects, `password` forms, `2FA/OTP` prompts, and `CAPTCHA` challenges.
  - Encrypts and persists `storage_state` (cookies + `localStorage`) per domain/profile using **Fernet AES** in `~/.scraper_agent/profiles/`.
  - Automatically redacts secrets (`password`, `totp_secret`, base64/URL-encoded variants) from logs and reports.
  - Supports 3 resolution modes: reusing saved profiles, auto-filling credentials (+ TOTP), or switching to a **headful** browser window for manual sign-in and resume.
- **Multi-User Concurrency**: Each job runs in an isolated `BrowserContext` and `browser_profiles/<profile_name>` directory, with SQLite page caching scoped by `profile_name`.
- **Comprehensive Crawl Controls**: `total_timeout_s`, `page_timeout_ms`, `max_pages`, `max_items`, `start_page`, `end_page`, `page_numbers`, `delay_between_pages_s`, `wait_until`, `wait_for_selector`, `headless`, `stealth`, `use_cache`, and `proxy`.
- **Smart Pagination (`PaginationEngine`)**: `auto`, `url_pattern` (`?page={page}`), `click_selector`, `infinite_scroll`, and `none`.
- **Hybrid & 0-API-Key Extraction (`ExtractionMode`)**:
  - **`auto` (Default)**: Uses CSS selectors (if provided or cached) → LLM extraction + auto-learns CSS selectors for pages 2..N; automatically falls back to **`markdown_only`** when no API key is configured (zero errors, zero tokens).
  - **`markdown_only` (0 API Key)**: Crawls via browser and returns Clean Markdown for the user or host AI (Antigravity / Codex / Claude) to parse with its own model.
  - **`css` (0 API Key)**: Extracts structured JSON directly via CSS selectors (`--css-selectors`).
  - **`llm`**: Forces LLM-based structured extraction (Gemini / OpenAI / Anthropic / local Ollama).
  - **`DataQualityJudge`**: Flags potential bot blocks and high missing-field ratios.
- **Multi-Format Reporting & Mandatory Provenance (`_meta`)**:
  - Exports `data.json`, `data.csv`, `report.md`, `report.html`, and `screenshots/*.png` with full telemetry (`raw_items_extracted`, `unique_items_extracted`, `duplicates_dropped`, duration, tokens, USD cost, learned CSS selectors).
  - Automatically normalizes relative URLs (`href`, `src`, `url`, `link`, `image`) against the page's final URL.
  - Attaches a mandatory **`_meta` (`ItemMeta`)** provenance block to **every extracted item** (across `llm`, `llm_vision`, `deterministic`, and `markdown_only` modes) for downstream auditing and seamless integration with **[analyst_agent](../analyst_agent/README.md)**:
    ```json
    {
      "name": "Item 1A",
      "price": "$10",
      "_meta": {
        "item_index": 1,
        "page_index": 1,
        "source_url": "https://example.com/catalog?page=1",
        "seed_url": "https://example.com/catalog",
        "domain": "example.com",
        "source_title": "Catalog Page 1",
        "extraction_method": "llm",
        "extracted_at": "2026-11-26T06:31:50.123456Z",
        "content_hash": "9f86d081884c7d65"
      }
    }
    ```

---

## Installation (After Cloning)

**Requirements:** Python `>= 3.9`, Node.js `>= 18` *(optional, for the `npx` wrapper)*.

```bash
git clone <YOUR_REPO_URL>
cd scraper_agent

# 1. Create virtual environment & install package
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -e ".[dev]"

# 2. Install Chromium for Playwright
playwright install chromium

# 3. Configure API Key (optional — skip if using 0-API-Key modes: markdown_only / css / Ollama)
cp .env.example .env
```

---

## Usage

### 1. CLI Interactive Wizard (Recommended for first-time setup / HITL login)
```bash
scraper-agent wizard
```

### 2. Web UI & REST/WebSocket API
Start the server and open `http://127.0.0.1:8000`:
```bash
scraper-agent serve --port 8000
```

### 3. Non-Interactive CLI (Scripts / AI Agents / CI)
```bash
# Auto mode (uses LLM if an API key is configured, otherwise falls back to markdown_only):
scraper-agent run \
  --url "https://books.toscrape.com/" \
  --prompt "Extract book title and price" \
  --max-pages 3 \
  --timeout 120 \
  --json

# Explicit 0-API-Key mode (Clean Markdown output):
scraper-agent run --url "https://books.toscrape.com/" --extract-mode markdown_only --json
```

### 4. Profile, Cache, Model & Schema Management
```bash
scraper-agent profiles                 # List saved encrypted auth profiles
scraper-agent clear-profile user_a     # Delete a specific profile (reset session)
scraper-agent clear-profile --all      # Delete all saved profiles
scraper-agent clear-cache              # Clear SQLite page & CSS selector cache
scraper-agent models                   # List available Gemini models for GEMINI_API_KEY
scraper-agent tool-schema              # Print JSON Schema for Function Calling
```

### 5. Running Multiple Users in Parallel
```bash
scraper-agent run --url "https://site.com/dashboard" --prompt "..." --profile-name user_a &
scraper-agent run --url "https://site.com/dashboard" --prompt "..." --profile-name user_b &
```

### 6. Using via `npx` Wrapper
```bash
cd npx_wrapper
npm link   # Run once for global CLI access
web-scraper-agent wizard
web-scraper-agent serve --port 8000
```

---

## AI Integrations (Per-Platform Guides)

- **Google Antigravity:** [docs/integrations/antigravity.md](docs/integrations/antigravity.md)
- **Cursor:** [docs/integrations/cursor.md](docs/integrations/cursor.md)
- **Claude Desktop & Claude Code:** [docs/integrations/claude.md](docs/integrations/claude.md)
- **OpenAI Codex CLI:** [docs/integrations/chatgpt.md](docs/integrations/chatgpt.md)
- **Windsurf, Cline, Zed & Chatbot REST/WebSocket:** [docs/integrations/other-mcp.md](docs/integrations/other-mcp.md)

See the full comparison matrix in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

---

## Testing

```bash
pytest -v tests/
```
