# Web Scraper Agent (`scraper-agent`)

A browser-based data collection agent built with **Playwright and LiteLLM**. Collect content from dynamic websites, complete interactive sign-in when needed, navigate paginated results, and export structured records with source provenance. Use an LLM provider for extraction, or run Markdown and CSS selector modes without an API key.

---

## Key Features

- **Flexible URL Input**: Supports single or multiple seed URLs with automatic deduplication.
- **Multi-Layer Authentication & Human-in-the-Loop (HITL)**:
  - Automatically detects HTTP `401/403`, `/login` redirects, `password` forms, `2FA/OTP` prompts, and `CAPTCHA` challenges.
  - Encrypts and persists `storage_state` (cookies + `localStorage` + IndexedDB) per domain/profile using **Fernet AES** in `~/.scraper_agent/profiles/`.
  - Redacts registered secrets (`password`, `totp_secret`, credential headers, provider keys and session tokens) recursively from logs, reports and provider inputs. Screenshots mask form controls and DOM elements containing registered secrets.
  - Supports 3 resolution modes: reusing saved profiles, auto-filling credentials (+ TOTP), or switching to a **headful** browser window for manual sign-in and resume.
- **Multi-User Concurrency**: Each job runs in an ephemeral `BrowserContext`. A selected account snapshot is loaded from the encrypted vault without merging unrelated domain/SSO profiles. Authenticated jobs do not persist raw HTML/Markdown in shared caches.
- **Comprehensive Crawl Controls**: `total_timeout_s`, `page_timeout_ms`, `max_pages`, `max_items`, `start_page`, `end_page`, `page_numbers`, `delay_between_pages_s`, `wait_until`, `wait_for_selector`, `headless`, `stealth`, `use_cache`, and `proxy`.
- **Smart Pagination (`PaginationEngine`)**: `auto`, `url_pattern` (`?page={page}`), `click_selector`, `infinite_scroll`, and `none`.
- **Hybrid & 0-API-Key Extraction (`ExtractionMode`)**:
  - **`auto` (default)**: Uses provided or cached CSS selectors when available; otherwise, uses LLM extraction and learns selectors for subsequent pages. Falls back to **`markdown_only`** when no API key is configured, without making LLM calls.
  - **`markdown_only` (0 API Key)**: Crawls via browser and returns clean Markdown for the user or host AI (Antigravity / Codex / Claude) to parse with its own model.
  - **`css` (0 API Key)**: Extracts structured JSON directly via CSS selectors (`--css-selectors`).
  - **`llm`**: Forces LLM-based structured extraction (Gemini / OpenAI / Anthropic / local Ollama).
  - **`DataQualityJudge`**: Flags potential bot blocks and high missing-field ratios. JSON Schema validates deterministic and LLM records locally; rejected records and malformed chunks are reported.
- **Multi-Format Reporting & Mandatory Provenance (`_meta`)**:
  - Exports `data.json`, `data.csv`, `report.md`, `report.html`, and `screenshots/*.png` with full telemetry (`raw_items_extracted`, `unique_items_extracted`, `duplicates_dropped`, duration, tokens, USD cost, learned CSS selectors).
  - Automatically normalizes relative URLs (`href`, `src`, `url`, `link`, `image`) against the page's final URL.
  - Attaches a mandatory **`_meta` (`ItemMeta`)** provenance block to every extracted item (across `llm`, `llm_vision`, `deterministic`, and `markdown_only` modes) for downstream auditing and integration with **[Data Analyst Agent](../analyst_agent/README.md)**:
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
# From the cloned workspace root:
cd scraper_agent

# 1. Create virtual environment & install package
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -e ../agent_ai -e ".[dev]"

# 2. Install Chromium for Playwright
playwright install chromium

# 3. Optional API-provider configuration (skip for Codex / ChatGPT or Gemini / Google account sign-in)
cp .env.example .env
```

---

## Usage

Open **AI Connection** in the web workbench, select **Codex / ChatGPT** or **Gemini / Google**, sign in, select a model, and use it as the primary AI. Existing Codex sign-in is detected; Gemini uses a private workbench sign-in profile. This choice is shared with Analyst and does not require an API key or `SCRAPER_LLM_MODEL` in `.env`. See [AI connections](../agent_ai/README.md) for Gemini runtime installation.

### 1. CLI Interactive Wizard (Recommended for first-time setup / HITL login)
```bash
scraper-agent wizard
```

### 2. Web UI & REST/WebSocket API
From the workspace root, run `./scraper_agent/start.sh` to start the workbench on port `8000` and open it in your default browser once the server is ready. The launcher reads `.env` and relative paths from the package directory. Extra arguments are passed to the CLI, for example `./scraper_agent/start.sh serve --port 8080` or `./scraper_agent/start.sh --help`. Use `./scraper_agent/start.sh serve --no-open` to start without opening a browser.

Start the server and open `http://127.0.0.1:8000`:
```bash
scraper-agent serve --port 8000
```

When invoking the CLI directly, add `--open` to open the workbench automatically.

### 3. Non-Interactive CLI (Scripts / AI Agents / CI)
```bash
# Auto mode (uses LLM if an API key is configured, otherwise falls back to markdown_only):
scraper-agent run \
  --url "https://books.toscrape.com/" \
  --prompt "Extract book title and price" \
  --max-pages 3 \
  --timeout 120 \
  --json

# Explicit 0-API-Key mode (clean Markdown output):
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

## Security and runtime behavior

### Navigation and network access

The default `SCRAPER_ORIGIN_APPROVAL=auto` follows public HTTP(S) redirects, SSO flows and application APIs across all websites without origin confirmation. Every request still checks its destination: private, loopback, link-local and reserved addresses remain blocked unless explicitly granted by server configuration. TLS checks stay enabled. Cookies and browser-generated OAuth headers follow browser origin/cookie rules; the job's supplied secret headers are restricted to seed/configured origins and are not copied to automatically discovered origins. Service workers and unguarded popups remain disabled.

Set `SCRAPER_ORIGIN_APPROVAL=ask` to require exact-origin review. Trusted origins can be configured with `auth.allowed_origins` (REST/Python), `--auth-origin` (CLI) or `auth_allowed_origins` (MCP). With authentication enabled and a HITL callback, a blocked redirect requests `origin_approval`. The workbench/CLI displays the exact origin for review. `approve_origin` authorizes the displayed origins for the current job. Without a callback, or with `auth.mode="none"`, unapproved destinations stay blocked in this review mode.

In review mode, authenticated cross-origin XHR/fetch calls also require exact-origin consent (`origin_purpose="api"` on the challenge). APIs discovered in the same batch are listed in `requested_origins` for one confirmation. Browser-generated OAuth headers are not silently removed and sent as unauthenticated requests: the request remains blocked until its API origin is approved. Configured secret headers remain bound to seed/explicitly configured origins in both modes.

In review mode, approvals apply only to the current job by default. To reuse them, select **Remember these origins for this profile and source** or submit `remember_origins=true` with `approve_origin`. Only the displayed list is saved, encrypted and bound to that profile, source origin and HTTP principal's vault. `clear-profile` and `clear-profile --all` revoke remembered approvals along with the saved session. The `auth_origins_loaded` event confirms reuse on a later job. Automatic mode does not require this checkbox.

On Firebase Crashlytics `/issues` lists, the crawler waits up to `params.page_timeout_ms` for stable rendered rows/issue links or an explicit empty state, rather than using the console header or network-idle as data. Open Shadow DOM text and issue links are included in extraction input. Empty filters, a loading timeout and an empty model response are reported separately. An explicit empty source skips extraction calls; set `extraction.allow_empty=true` only when an empty result is expected. Failure reports retain the final URL, extraction method, token/cost counts and a masked screenshot when enabled. Schema inference receives source URLs as context.

In `auto` extraction without an explicit output schema or CSS selectors, a model 404 during schema inference returns Markdown content with a warning and `partial` status. It does not switch to another paid model. Forced `llm` mode still fails; select a model available to your key to restore structured extraction.

Private destinations and proxies can be authorized only by server-side `SCRAPER_ALLOWED_NETWORKS` and `SCRAPER_ALLOWED_PROXIES`, not by job payloads. See [.env.example](.env.example). Keep these grants narrow. An egress firewall or isolated runtime remains appropriate for an internet-facing deployment; application checks are not a substitute for network isolation against DNS/transport races.

### Sessions, cache and logout

The vault is the only durable session source; Chromium profiles are temporary. Cookies, localStorage and IndexedDB are restored before navigation in `auto`, `profile` and `interactive` modes. By default, configured username/password/TOTP are tried before manual sign-in; HTTP Basic credentials are restricted to the first seed origin. If interaction is needed, `SCRAPER_AUTO_RESUME_AUTH=true` opens the browser and watches login completion, so no Done/Resume click is required. Provider login, CAPTCHA, 2FA and account permissions still require valid credentials or the user's action. Set this option to `false` for manual resume. Session snapshots are saved after the source access checks and retain rotated tokens; `save_session=false` is respected. IndexedDB snapshots require Playwright 1.51+ and are needed for applications such as Firebase Authentication ([Playwright documentation](https://playwright.dev/python/docs/api/class-browsercontext#browser-context-storage-state)). Explicit profile names do not import global domain/Google profiles. Concurrent calls on one agent instance are serialized; separate agent instances can run in parallel with independent contexts.

Firebase's visible “The project does not exist or you do not have permission to list apps in the project” page is an `access_denied` challenge, including when served with HTTP 200. It is never extracted as a Crashlytics record. **Switch Google account (new session)** (`switch_account` in REST) opens a fresh browser context without the previous account's cookies, IndexedDB or credential headers. The previous saved profile is retained until project access is verified. Verify the project ID and use an authorized account. A project administrator can grant **Firebase Crashlytics Viewer** (`roles/firebasecrashlytics.viewer`), which includes `firebase.clients.list` and Crashlytics read access ([Google IAM documentation](https://docs.cloud.google.com/iam/docs/roles-permissions/firebasecrash)). Login alone does not grant project access.

Raw page caching is enabled only for `auth.mode="none"` without extra headers. It preserves final URL and a separate cache-hit indicator. Jobs that can access authenticated content do not read or write shared raw-page caches. Learned selectors can be reused within a job without persisting private page content.

`clear-profile` removes the encrypted snapshot, purges **all legacy persistent Chromium directories** and invalidates shared caches. This deliberate cleanup prevents old session copies from surviving a logout; it can also remove other legacy browser sessions. Already running ephemeral contexts must be stopped separately if immediate revocation is required. Browser state written by older versions is not imported automatically, so some accounts require signing in again.

The workbench's **Clear cache and profiles** button requests confirmation, stops the current HTTP principal's active jobs and waits for browser shutdown before clearing page/selector caches, saved profiles, remembered origins and legacy browser state in that principal's vault. Other HTTP users, CLI/SDK vaults, configuration, installation keys and exported reports remain intact. `POST /api/storage/clear` requires the authenticated workbench session/token and `{"confirm":true}`; new jobs from that principal are rejected while cleanup runs. The UI clears credential inputs and shows a result or retryable error.

### HTTP, WebSocket and artifacts

Open `/` locally to establish an HttpOnly, SameSite=Strict session. Every API/WebSocket/artifact request authenticates and checks Host/Origin. Each principal can access only its own jobs and artifacts. Vaults for HTTP principals are stored separately under `http_users/`; they do not implicitly access trusted local CLI/stdio MCP profiles.

For remote access, configure a long random `SCRAPER_API_TOKEN` or named `SCRAPER_API_TOKENS`, approved `SCRAPER_ALLOWED_HOSTS`, and HTTPS. Browsers use HTTP Basic (any username, token as password); API clients may use `Authorization: Bearer <token>`. One shared token grants one shared principal; use separate named tokens for separate users. Browser identity cookies are encrypted and authenticated with a key derived from the installation vault key, so a restart retains access to the same HTTP profile directory. API access expires after 12 hours; local bootstrap can renew the same browser identity within 30 days. Keep the same browser, host and profile name. Clearing cookies, changing installation keys, or using a different browser creates a different identity; configured token changes revoke the previous token principal. Job history and artifact access grants remain in memory and reset when the server restarts. CLI/SDK/stdio MCP remain trusted local interfaces.

HTML artifacts additionally receive a restrictive CSP sandbox. The API catches runner failures, marks jobs terminal and clears pending auth state instead of leaving jobs running indefinitely.

### Data contracts and extraction modes

- `llm` always performs LLM extraction; selector reuse is reserved for `auto`/`css`.
- HTTP errors and empty extraction are failures. For a legitimately empty page, explicitly set `extraction.allow_empty=true` or use `--allow-empty`.
- Output schemas are validated locally; network/filesystem schema references are rejected. Malformed JSON chunks and schema rejections produce visible warnings and partial/failed results.
- Inferred schemas are checked before extraction. Recognized model field lists such as `{"items":[{"field":"title","type":"string"}]}` are converted into JSON Schema with a visible warning. Other invalid inferred schemas are discarded; extraction continues from the original prompt without a schema and returns `partial`. Explicit user schemas are never automatically rewritten: invalid schemas fail before browser navigation/provider extraction with a concise error.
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
