# AI Web Browser Scraping Agent (`scraper-agent`)

An AI-powered browser scraping agent built with **Playwright + LiteLLM** (supporting Gemini, OpenAI, Anthropic, Ollama, and **0-API-Key** extraction modes), inspired by the architectures of `browser-use`, `skyvern`, `crawl4ai`, `Scrapegraph-ai`, and `firecrawl`.

---

## Key Features

- **Flexible URL Input**: Supports single or multiple seed URLs with automatic deduplication.
- **Multi-Layer Authentication & Human-in-the-Loop (HITL)**:
  - Automatically detects HTTP `401/403`, `/login` redirects, `password` forms, `2FA/OTP` prompts, and `CAPTCHA` challenges.
  - Encrypts and persists `storage_state` (cookies + `localStorage`) per domain/profile using **Fernet AES** in `~/.scraper_agent/profiles/`.
  - Redacts registered secrets (`password`, `totp_secret`, credential headers, provider keys and session tokens) recursively from logs, reports and provider inputs. Screenshots mask form controls and DOM elements containing registered secrets.
  - Supports 3 resolution modes: reusing saved profiles, auto-filling credentials (+ TOTP), or switching to a **headful** browser window for manual sign-in and resume.
- **Multi-User Concurrency**: Each job runs in an ephemeral `BrowserContext`. A selected account snapshot is loaded from the encrypted vault without merging unrelated domain/SSO profiles. Authenticated jobs do not persist raw HTML/Markdown in shared caches.
- **Comprehensive Crawl Controls**: `total_timeout_s`, `page_timeout_ms`, `max_pages`, `max_items`, `start_page`, `end_page`, `page_numbers`, `delay_between_pages_s`, `wait_until`, `wait_for_selector`, `headless`, `stealth`, `use_cache`, and `proxy`.
- **Smart Pagination (`PaginationEngine`)**: `auto`, `url_pattern` (`?page={page}`), `click_selector`, `infinite_scroll`, and `none`.
- **Hybrid & 0-API-Key Extraction (`ExtractionMode`)**:
  - **`auto` (Default)**: Uses CSS selectors (if provided or cached) → LLM extraction + auto-learns CSS selectors for pages 2..N; automatically falls back to **`markdown_only`** when no API key is configured (zero errors, zero tokens).
  - **`markdown_only` (0 API Key)**: Crawls via browser and returns Clean Markdown for the user or host AI (Antigravity / Codex / Claude) to parse with its own model.
  - **`css` (0 API Key)**: Extracts structured JSON directly via CSS selectors (`--css-selectors`).
  - **`llm`**: Forces LLM-based structured extraction (Gemini / OpenAI / Anthropic / local Ollama).
  - **`DataQualityJudge`**: Flags potential bot blocks and high missing-field ratios. JSON Schema validates deterministic and LLM records locally; rejected records and malformed chunks are reported.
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
From the workspace root, run `./scraper_agent/start.sh` to start the workbench on port `8000`. The launcher reads `.env` and relative paths from the package directory. Extra arguments are passed to the CLI, for example `./scraper_agent/start.sh serve --port 8080` or `./scraper_agent/start.sh --help`.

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

## Security and changed behavior

### Navigation and network access

Seed URLs, pagination URLs and every Chromium HTTP request (including redirect hops) are restricted to HTTP(S). Private, loopback, link-local and reserved IP addresses are blocked by default, including hostname resolutions into those ranges. New top-level origins must be explicitly approved through `auth.allowed_origins` (REST/Python), `--auth-origin` (CLI) or `auth_allowed_origins` (MCP). The usual same-host HTTP-to-HTTPS upgrade is allowed. Credential headers are restricted to approved origins; service workers and unguarded popup navigation are disabled. TLS certificate checks are enabled.

Private destinations and proxies can be authorized only by server-side `SCRAPER_ALLOWED_NETWORKS` and `SCRAPER_ALLOWED_PROXIES`, not by job payloads. See [.env.example](.env.example). Keep these grants narrow. An egress firewall or isolated runtime remains appropriate for an internet-facing deployment; application checks are not a substitute for network isolation against DNS/transport races.

### Sessions, cache and logout

The vault is the only durable session source; Chromium profiles are temporary. Cookies and localStorage are restored before navigation. Explicit profile names do not import global domain/Google profiles. Concurrent calls on one agent instance are serialized; separate agent instances can run in parallel with independent contexts.

Raw page caching is enabled only for `auth.mode="none"` without extra headers. It preserves final URL and a separate cache-hit indicator. Jobs that can access authenticated content do not read or write shared raw-page caches. Learned selectors can be reused within a job without persisting private page content.

`clear-profile` removes the encrypted snapshot, purges **all legacy persistent Chromium directories** and invalidates shared caches. This deliberate cleanup prevents old session copies from surviving a logout; it can also remove other legacy browser sessions. Already running ephemeral contexts must be stopped separately if immediate revocation is required. Browser state written by older versions is not imported automatically, so some accounts require signing in again.

### HTTP, WebSocket and artifacts

Open `/` locally to establish an HttpOnly, SameSite=Strict session. Every API/WebSocket/artifact request authenticates and checks Host/Origin. Each principal can access only its own jobs and artifacts. Vaults for HTTP principals are stored separately under `http_users/`; they do not implicitly access trusted local CLI/stdio MCP profiles.

For remote access, configure a long random `SCRAPER_API_TOKEN` or named `SCRAPER_API_TOKENS`, approved `SCRAPER_ALLOWED_HOSTS`, and HTTPS. Browsers use HTTP Basic (any username, token as password); API clients may use `Authorization: Bearer <token>`. One shared token grants one shared principal; use separate named tokens for separate users. Unconfigured local browser sessions are temporary identities; use configured tokens when stable access to saved HTTP profiles is needed. Job history and access grants are in memory and reset when the server restarts. CLI/SDK/stdio MCP remain trusted local interfaces.

HTML artifacts additionally receive a restrictive CSP sandbox. The API catches runner failures, marks jobs terminal and clears pending auth state instead of leaving jobs running indefinitely.

### Data contracts and extraction modes

- `llm` always performs LLM extraction; selector reuse is reserved for `auto`/`css`.
- HTTP errors and empty extraction are failures. For a legitimately empty page, explicitly set `extraction.allow_empty=true` or use `--allow-empty`.
- Output schemas are validated locally; network/filesystem schema references are rejected. Malformed JSON chunks and schema rejections produce visible warnings and partial/failed results.
- A user clicking `interactive_done` does not bypass final authentication verification.
- Provenance records describe the actual final URL, including cached redirects. Cache hits and item-limit truncation are reported separately from extraction method and duplicates.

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
LITELLM_LOCAL_MODEL_COST_MAP=True pytest -v tests/
```

The suite includes isolated provider fakes and real Chromium checks against local mock servers: redirect boundaries, credential headers, localStorage restore, logout, cache provenance and file-navigation rejection. Test servers are explicitly approved through test-only network settings.
