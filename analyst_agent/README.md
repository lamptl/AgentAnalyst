# Data Analyst Agent (`analyst-agent`)

Prepare datasets, run analysis skills, compare findings with a reference project, and publish reports with source citations. Built with **LiteLLM, Pydantic v2, and FastAPI**, the agent uses a five-stage pipeline for data preparation, coordination, analysis, integrity checks, and reporting.

The package has its own `.env`, `ANALYST_` settings, web workbench on port `8001`, CLI, skill definition, and MCP server. It accepts `scraper_agent` outputs and external `.json`, `.csv`, `.jsonl`, and `.md` datasets. Analysis can run deterministically without an LLM or use a configured provider for additional interpretation.

---

## Key Features

### 1. Combine three input sources in a single run
- **Option 1 — `scraper_agent` Outputs (`--source`)**: One-click selection from discovered `scraper_agent/outputs/job_*` directories or explicit `data.json` paths.
- **Option 2: Embedded scraping tasks (`scrape_tasks`)**: Select **+ Add scraping task** or use `PipelineTaskRequest` to configure URLs, extraction mode (`auto`, `llm`, `markdown_only`, or `css`), extraction instructions, pagination, page and item limits, timeouts, authentication, and browser visibility.
- **Option 3 — External Browser / Local Files (`.json`, `.csv`, `.jsonl`, `.md`, `.txt`)**: Upload files directly from your browser file picker (`POST /api/sources/upload`) or browse local directories via the built-in Server File Browser (`GET /api/fs/browse`). Automatically normalizes records and attaches mandatory `_meta.source_url` provenance.

### 2. Thirteen built-in skills and custom skills
Select one or more skills, or use `--skills all`, to process the same dataset in a single run:

| # | Skill ID (`--skills`) | Category | What It Produces | Standalone Artifact |
| :--- | :--- | :--- | :--- | :--- |
| **1** | `executive_report` | `reporting` | Executive summary, headline KPIs, domain breakdown & strategic takeaways | `insights.md`, `insights.html` |
| **2** | `trend_analysis` | `analytics` | Dominant patterns, topic clusters, quantitative ranges & anomalies | `analysis.json` |
| **3** | `forecast_prediction` | `forecasting` | Descriptive P25 / median / P75 bounds for an explicitly selected `scenario_metric`; no future predictions or probabilities | `analysis.json` |
| **4** | `chart_power` | `visualization` | Interactive Chart.js BI visualizations (Bar, Line, Doughnut, Distribution) | **`charts_dashboard.html`** |
| **5** | `data_bug_doctor` | `data_quality` | Detects absent/null fields and two-sided IQR outliers; logs numeric median imputation separately from observed values | **`repaired_data.json`** |
| **6** | `ui_ux_designer` | `design_ui` | Data-driven UI/UX architecture, Design Tokens, filters & runnable prototype app | **`ui_prototype.html`** |
| **7** | `project_improver` | `engineering` | Reference project gap analysis and a prioritized **`P0/P1/P2`** engineering backlog | `insights.md`, `analysis.json` |
| **8** | `slide_deck_builder` | `presentation` | 5–10 slide executive deck with keyboard arrow navigation (`←` / `→`) | **`slide_deck.html`** |
| **9** | `competitor_intel` | `strategy` | Competitive Battlecard & 4-quadrant **SWOT Matrix** | `insights.md` |
| **10** | `seo_content_strategist` | `strategy` | High-frequency keyword clusters, content gaps & editorial topic pillars | `insights.md` |
| **11** | `knowledge_graph_rag` | `analytics` | Mermaid Entity-Topic Knowledge Graph (`flowchart LR`) + grounded RAG Q&A pairs | `insights.md` |
| **12** | `automation_alert_rules` | `engineering` | Automated threshold & schema-drift monitoring rules for Cron/Webhooks | **`alert_rules.json`** |
| **13** | `isolated_bugfix` | `engineering` | Impact triage, isolated code investigation and repairs, independent tests, and revision-bound reviewed application | **`repair_draft.json`, `repair.patch`** |
| **+N** | *Custom Skills* | `custom` | Create and save reusable custom skills via Web UI (`+ Skill`), REST API, or MCP | `.analyst_data/custom_skills.json` |

### 3. Five-stage analysis pipeline
1. **Stage 1 — Outer Loop Buffer & Mechanical Refinery (`RefineryBufferAgent`)**:
   - 0-token cleaning, currency/number parsing (`22.990.000đ`, `$1,299.50`, `4.8/5`, `1.5k` $\rightarrow$ `<field>_num`), cross-job deduplication via `_meta.content_hash`, field coverage audit, and exact statistics (`min`, `max`, `mean`, `median`, `p25`, `p75`, `url_index`).
2. **Stage 2 — Chief of Staff Coordinator (`ChiefAnalystCoordinator` + `ReferenceProjectLoader`)**:
   - Synthesizes a high-level **Forest View**, loads your optional **Reference Project** (`README.md`, `pyproject.toml`/`package.json`, tech stack, key files), and plans specialist execution.
3. **Stage 3 — Constrained Inner Loop (Specialists + Multi-Skill Executor)**:
   - Runs `TrendPatternAgent`, `DeepDiveEnrichmentAgent` (with optional callback to `scraper_agent` to re-scrape sparse `_meta.source_url` links), `GapImprovementAgent`, and `MultiSkillExecutor`.
4. **Stage 4 — Independent Grounding Verifier & Self-Healing Loop (`GroundingVerifierAgent`)**:
   - Checks exact `(item_index, source_url)` pairs, supplied content hashes, supporting excerpts and declared statistics. Invalid evidence is preserved for rejection and bounded LLM retries; it is never replaced with an unrelated record.
   - Repeats checks after all selected skills finish. Unsupported skill enhancements are rejected and recorded. The score describes mechanical integrity, not factual confidence or semantic proof. LLM interpretations remain explicitly unchecked and produce `completed_with_warnings`.
5. **Stage 5 — Multi-Format Publisher (`ReportPublisher`)**:
   - Exports customizable output formats: `analysis.json`, `insights.md`, `insights.html`, `enriched_data.csv`, `task_manifest.json`, plus per-skill HTML/JSON artifacts.
   - `insights.html` safely renders skill Markdown into styled HTML tables/headings (XSS-escaped), and both `insights.md` and `insights.html` fold verbose technical verification diagnostics into a collapsible `<details>` appendix at the bottom of the report.

### 4. Web workbench and live progress
- **Overall Progress Bar (`0%` $\rightarrow$ `100%`)** & **6-Stage Visual Pipeline Stepper** (`1. Scrape Data` $\rightarrow$ `2. Buffer Clean` $\rightarrow$ `3. Coordinator` $\rightarrow$ `4. Multi-Skills` $\rightarrow$ `5. Verifier` $\rightarrow$ `6. Publish`).
- **Live Progress & Stage Log Console** streamed over WebSocket with stage/skill filtering.
- **Standalone Task History Switcher** to monitor and switch between multiple jobs.

---

## Installation and configuration

Install the workspace packages using the [workspace setup instructions](../README.md#1-install-the-packages). For account-based AI, open **AI Connection** in the workbench, select **Codex / ChatGPT** or **Gemini / Google**, sign in, select a model, and choose **Use as primary AI**. This selection is shared with Scraper and does not require API keys or `ANALYST_LLM_MODEL` in `.env`. See [AI connections](../agent_ai/README.md) for the Gemini runtime installation.

For optional API or local-model configuration:

```bash
cd analyst_agent

# Configure an optional LLM provider; leave credentials unset for deterministic processing.
cp .env.example .env
```

Analyst-specific settings use the `ANALYST_` prefix, including `ANALYST_LLM_MODEL`, `ANALYST_DATA_DIR`, `ANALYST_OUTPUT_DIR`, and `ANALYST_SCRAPER_OUTPUT_DIR`. Provider credentials use their standard environment variable names, such as `OPENAI_API_KEY`. Embedded scraper settings use the `SCRAPER_` prefix.

---

## Usage

### Isolated repairs with reviewed application

Select **Isolated Bug Repair & Reviewed Apply** and a Git reference project. Configure a real test command or use Flutter/pytest/npm detection, then run analysis. The coding worker uses the account and model chosen in AI Connection. Gemini receives bounded source context and returns hash-checked snapshot edits; independent group tests can trigger a retry. Codex CLI remains required as the offline sandbox for tests, even for Gemini, and no Codex model is called by the Gemini worker. Worker usage is separate from analysis calls and is not included in Analyst token/cost totals.

Preparation copies the current tracked and non-ignored untracked files into an independent repository; it preserves existing staged/unstaged source changes and never uses the original stash or branch. Recognized credential files, symlinks, and runtime directories are excluded; inspect `excluded_paths` in the draft. Available Flutter dependency maps are copied as read-only test context, with local absolute package roots remapped into the snapshot. SDKs and dependencies must already be usable inside the sandbox; the workflow does not retry with unrestricted filesystem or network access. One explicit permission profile is used for the worker and independent tests: only the snapshot is writable, the original checkout is denied, and subprocess networking is disabled. The sandbox probe must pass before code or tests run. See the [Codex sandbox configuration reference](https://developers.openai.com/codex/config-reference).

When the draft is ready, open its skill result, select **Review repair diff and tests**, inspect the diff/logs, and select **Apply reviewed patch to project**. Application requires explicit confirmation of the reviewed revision and rechecks source files, HEAD/branch, candidate bytes, patch, and test evidence. Conflicts return an error without replacing the conflicting work. Successful application creates uncommitted changes, retains backups, and preserves the original index and stash. Interrupted writes are rolled back where safe; `recovery_required` includes backups and recovery errors for manual review.

Standalone commands:

```bash
analyst-agent repair-prepare --source /path/to/bugs.json --project /path/to/project \
  --max-groups 3 --test-command 'flutter test --no-pub'
analyst-agent repair-preview REPAIR_DRAFT_ID
# Only after reviewing the diff and approving this exact revision:
analyst-agent repair-apply REPAIR_DRAFT_ID --revision REVIEWED_REVISION --confirm
```

Generic bug lists can omit telemetry counts; impact remains unknown rather than fabricated. In the local browser, open **Choose folder**, enter the absolute project path, and click **Allow and select project** to grant access immediately. Grants are saved in `ANALYST_DATA_DIR/.reference-projects.json` and survive restarts; `.env` changes are unnecessary. Remote deployments must preconfigure `ANALYST_ALLOWED_REFERENCE_ROOTS`. Approval permits reading and draft preparation; applying a patch still requires its own review and confirmation. Repair storage (`ANALYST_DATA_DIR/remediations`) must be outside the target repository. This execution/apply workflow currently supports macOS and Linux. Selecting `isolated_bugfix` without `remediation` options produces `requires_input`, so CLI/MCP `--skills all` does not implicitly authorize a coding run. See the reusable [isolated-bugfix skill](skills/isolated-bugfix/SKILL.md).

### Automatic dataset-shape profiling (7 data profiles)

Before executing skills, `detect_dataset_profile` (`skills_engine/data_profiles.py`) classifies the dataset in 0 tokens into one of **7 structural profiles** and detects the preferred report language (`vi` or `en` from the user goal and dataset content):

1. `crash_telemetry` — Application crash/error logs (handled by `CrashProfile`).
2. `lottery_results` — Lottery draw feeds (e.g., `xskt.vn`): deterministically parses draw dates, splits concatenated multi-number prize tiers into `_parsed_prizes`, computes descriptive last-2-digit & leading-digit (0–9) frequencies, and reconciles against 30-draw archives.
3. `commerce_catalog` — Product catalogs with pricing, ratings, and commercial attributes.
4. `reviews_feedback` — Customer reviews/comments (enables Sentiment Distribution charts).
5. `news_content` — Articles, news feeds, and content directories.
6. `financial_metrics` — Quantitative KPI / numeric tables.
7. `general` — General structured datasets.

Each skill adapts its charts, quality checks, Q&A, slides, and alert candidates to the detected profile (for example, suppressing meaningless sentiment charts on non-opinion datasets and surfacing a clear goal-mismatch note if a commercial goal is run on non-commercial data).

### Crash telemetry and remediation analysis

Datasets with crash locations, error details, and event-window fields are analyzed as crash telemetry. The built-in skills rank all platforms before selecting top records, group impact by location/method and reported patch status, preserve observed counts, and produce issue-level remediation tasks and Q&A. Flutter references are detected through `pubspec.yaml`; bounded excerpts are read from matching source files inside the approved reference directory. Matched code is context, not proof that a patch works or has shipped.

Use `executive_report,trend_analysis,chart_power,data_bug_doctor,project_improver,slide_deck_builder,knowledge_graph_rag,automation_alert_rules` for crash triage. SEO, competitor analysis, and UI design report `not_applicable` for this schema. Descriptive scenario bounds remain optional and require an explicit metric.

The report separates mechanical integrity from goal completion (`verification.goal_status` and `goal_gaps`). Missing issue IDs, detail URLs, full stack traces, release evidence, or reproducible tests remain visible limitations. Input patch labels are never treated as independently verified fixes. Per-issue affected-user counts are not summed into overall unique users; overlapping 7d/30d/90d windows are not presented as a time series.

Monitoring artifacts are specifications: `enabled=false` until required baselines, sample sizes, release scope, and thresholds are configured. Custom skills without an LLM return `requires_input` and a dataset summary rather than claiming their instructions ran.

### 1. Standalone Web UI Workbench (Port `8001`)
Runs independently alongside `scraper-agent` (which uses port `8000`):
```bash
../scraper_agent/.venv/bin/analyst-agent serve --port 8001
```
Open **`http://127.0.0.1:8001`** in your browser.

### 2. CLI — Multi-Skill Analysis on Existing Data (`run`)
```bash
# List all built-in and custom skills
../scraper_agent/.venv/bin/analyst-agent skills

# List discovered scraper_agent job outputs
../scraper_agent/.venv/bin/analyst-agent list-scrape-jobs

# Run selected skills with Reference Project Gap Analysis
../scraper_agent/.venv/bin/analyst-agent run \
  --source ../scraper_agent/outputs/<job_id> \
  --skills executive_report,trend_analysis,forecast_prediction,chart_power,data_bug_doctor,ui_ux_designer,project_improver,slide_deck_builder \
  --scenario-metric price_num \
  --ref-project ../scraper_agent \
  --goal "Analyze trends, create charts and presentation slides, design a UI prototype, and recommend improvements"

# Or run all analysis skills at once and output JSON (repair execution requires explicit options)
../scraper_agent/.venv/bin/analyst-agent run \
  --source ../scraper_agent/outputs/<job_id> \
  --skills all \
  --json
```

### 3. CLI — End-to-End Task Manager Pipeline (`pipeline`)
Automatically scrapes target URL(s) first, then runs the full 5-stage multi-skill analysis:
```bash
../scraper_agent/.venv/bin/analyst-agent pipeline \
  --url "https://news.ycombinator.com" \
  --skills executive_report,trend_analysis,chart_power,slide_deck_builder,project_improver \
  --ref-project ../scraper_agent \
  --goal "Collect web data, analyze trends, build presentation slides, and recommend improvements" \
  --max-pages 2
```

### 4. Python SDK
```python
from analyst_agent import DataAnalystAgent, TaskManagerAgent
from analyst_agent.config import AnalysisRequest, PipelineTaskRequest, EmbeddedScrapeTaskConfig

# A. Analyze existing data.json / CSV / JSONL with multiple skills
agent = DataAnalystAgent()
report = await agent.run(
    AnalysisRequest(
        data_sources=["../scraper_agent/outputs/job_xxx/data.json"],
        skills=["executive_report", "trend_analysis", "chart_power", "slide_deck_builder", "project_improver"],
        goal="Analyze trends and recommend actionable improvements",
        reference_project_path="../scraper_agent",
    )
)

# B. End-to-End Pipeline with '+' Embedded Scrape Task Configs
manager = TaskManagerAgent()
result = await manager.run_task(
    PipelineTaskRequest(
        scrape_tasks=[
            EmbeddedScrapeTaskConfig(
                task_label="Competitor Pricing",
                urls=["https://example.com/pricing"],
                extract_mode="auto",
                max_pages=2,
            )
        ],
        skills=["executive_report", "chart_power", "project_improver"],
        goal="Collect pricing data and compare it with the current project",
        reference_project_path="../scraper_agent",
    )
)
```

---

## Integrity, errors and HTTP access

- Embedded scraping defaults to automatic authorization across websites (`SCRAPER_ORIGIN_APPROVAL=auto`): public HTTP(S) redirects, OAuth/SSO and browser-generated API authentication do not require origin confirmations. Configured credentials are tried automatically, and saved sessions are reused. If login is needed, the browser opens on the server machine; complete provider login/2FA there and the pipeline resumes automatically (`SCRAPER_AUTO_RESUME_AUTH=true`). The Done/Resume button remains a fallback. Private networks remain server-controlled, and supplied secret headers/passwords are not forwarded to arbitrary newly discovered origins.
- To use origin review instead, set `SCRAPER_ORIGIN_APPROVAL=ask`. Configure trusted SSO origins via **Trusted sign-in origins (SSO)** (`auth_allowed_origins` in Python/REST), or review the displayed origin/API list. Check **Remember these origins for this profile and source** to reuse the exact approved list for the same profile and source. REST clients use `remember_origins=true` with `approve_origin` at `POST /api/jobs/{job_id}/auth/resume`. `SCRAPER_AUTO_RESUME_AUTH=false` restores manual login completion. These scraper settings also work in the analyst server's `.env`.
- Firebase project permission pages pause as `access_denied` rather than becoming extracted records. Use **Switch Google account (new session)** to sign in from a fresh session, or **Check updated permissions** after a project administrator grants access. The existing saved profile is retained until the replacement account can access the target project. Also verify the project ID; authentication does not establish IAM permission.
- **Clear scraper cache and profiles** stops the shared workbench's active pipelines before clearing the embedded scraper's page/selector caches, saved sessions and remembered origins. This embedded store is shared with trusted CLI/SDK usage; separate scraper HTTP users' vaults are preserved. Reports, uploads, skills and configuration remain intact. The authenticated `POST /api/storage/clear` requires `{"confirm":true}`. External CLI/SDK processes sharing this store must be stopped separately before reset if they are still running.
- A provider model 404 is separate from browser navigation errors. In scraper `auto` mode without an explicit schema or selectors, a model 404 during schema inference falls back to Markdown content and marks the result partial with a warning. Forced `llm` extraction still fails. Select a model available to your API key to restore structured extraction, or choose `markdown_only` explicitly. Analyst `deterministic_only` controls analysis, not the embedded scraper's extraction mode.
- `mode="llm"` requires credentials. `auto` without credentials switches to deterministic processing with an explicit warning. Stage fallbacks, rejected records and scrape failures are included in reports; a partially successful pipeline returns `completed_with_warnings`.
- Malformed JSONL rows are counted with line numbers. An input with no usable records fails. After deep rescraping, derived numeric values, statistics, coverage and content hashes are recomputed; previous values and the retrieval source remain in `_meta.enrichment_history`.
- `forecast_prediction` is retained as a compatible skill ID for **descriptive scenario bounds**. Select `--scenario-metric price_num` (or `scenario_metric` in Python/REST/MCP). Identifier fields are excluded. Without an eligible metric, the skill reports why it cannot run; it invents no probabilities or future values.
- Data Bug Doctor records each imputed value and its original presence/value in `_meta.repairs`. Outliers are flagged for source review, not reported as source-verified repairs.
- Open the local workbench at `/` to establish an HttpOnly browser session. API, WebSocket and output requests require that session or a configured token. Cross-origin requests and unapproved Host headers are rejected.
- HTTP file access defaults to uploaded data, analyst outputs and the configured scraper output directory. Local users approve reference projects through **Choose folder > Allow and select project**. Deployments can preconfigure JSON arrays in `ANALYST_ALLOWED_SOURCE_ROOTS` and `ANALYST_ALLOWED_REFERENCE_ROOTS`. Reference project directories are not implicitly approved, and remote clients cannot add host project grants. Symlink escapes and hidden paths are rejected. These HTTP restrictions do not change trusted local CLI/SDK/stdio MCP access.
- For remote deployment, set `ANALYST_API_TOKEN` and `ANALYST_ALLOWED_HOSTS`, and serve through HTTPS. The browser accepts HTTP Basic login (username `analyst`, password equal to the token); programmatic clients can send `Authorization: Bearer <token>`. This is one shared authenticated workbench, not a tenant-isolated service.
- Generated HTML escapes embedded data and DOM text. HTTP-served artifacts additionally use CSP sandboxing without `allow-same-origin`, and cannot connect to the workbench API.

See [.env.example](.env.example) for configuration examples.

## AI Chat Integrations (Per-Platform MCP / CLI / Skill Guides)

- **Google Antigravity:** [docs/integrations/antigravity.md](docs/integrations/antigravity.md)
- **Cursor:** [docs/integrations/cursor.md](docs/integrations/cursor.md)
- **Claude Desktop & Claude Code:** [docs/integrations/claude.md](docs/integrations/claude.md)
- **OpenAI Codex CLI & ChatGPT:** [docs/integrations/chatgpt.md](docs/integrations/chatgpt.md)
- **Windsurf, Cline, Zed & Chatbot REST/WebSocket:** [docs/integrations/other-mcp.md](docs/integrations/other-mcp.md)

See the full integration matrix in [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) and the Agent Skill definition in [skills/data-analyst-agent/SKILL.md](skills/data-analyst-agent/SKILL.md).

---

## Testing

```bash
LITELLM_LOCAL_MODEL_COST_MAP=True ../scraper_agent/.venv/bin/pytest -v tests/
```

Tests isolate provider credentials and use fake LLMs. The optional real-browser regression uses `playwright` and an already installed Chromium; it stubs CDN responses and checks that injected scripts/event handlers never execute while charts and filtering still work. It skips when Playwright or Chromium is unavailable.
