# AI Data Analyst & Multi-Skill Processing Agent (`analyst-agent`)

An autonomous **5-Stage Closed-Loop Data Refinery, Multi-Skill Analyst, Reference Project Comparator & Mechanical Integrity Verifier** built with **LiteLLM + Pydantic v2 + FastAPI/WebSocket**.

Designed to run **100% independently** (with its own `.env`, `ANALYST_` config prefix, port `8001` Web Workbench, CLI, Skill, and MCP Server) while seamlessly consuming data from `scraper_agent` or any external `.json`, `.csv`, `.jsonl`, or `.md` dataset.

---

## Key Features

### 1. Three Flexible Input Modes (Combinable in a Single Run)
- **Option 1 — `scraper_agent` Outputs (`--source`)**: One-click selection from discovered `scraper_agent/outputs/job_*` directories or explicit `data.json` paths.
- **Option 2 — Embedded `+ Config Cào Data` (`scrape_tasks`)**: Configure 1 or more full `scraper_agent` crawl tasks (URLs, Extraction Mode `auto`/`llm`/`markdown_only`/`css`, Prompt, Pagination, Max Pages/Items, Timeout, Auth/Profile, Headless) directly inside `analyst-agent` via the **`+ Config Cào Data`** modal or `PipelineTaskRequest`.
- **Option 3 — External Browser / Local Files (`.json`, `.csv`, `.jsonl`, `.md`, `.txt`)**: Upload files directly from your browser file picker (`POST /api/sources/upload`) or browse local directories via the built-in Server File Browser (`GET /api/fs/browse`). Automatically normalizes records and attaches mandatory `_meta.source_url` provenance.

### 2. 12+ Combinable Data Processing Skills (`--skills`) + Custom Skill Builder
Select **1, multiple, or all 12+ skills** to execute on the **same dataset** in a single run:

| # | Skill ID (`--skills`) | Category | What It Produces | Standalone Artifact |
| :--- | :--- | :--- | :--- | :--- |
| **1** | `executive_report` | `reporting` | Executive summary, headline KPIs, domain breakdown & strategic takeaways | `insights.md`, `insights.html` |
| **2** | `trend_analysis` | `analytics` | Dominant patterns, topic clusters, quantitative ranges & anomalies | `analysis.json` |
| **3** | `forecast_prediction` | `forecasting` | Descriptive P25 / median / P75 bounds for an explicitly selected `scenario_metric`; no future predictions or probabilities | `analysis.json` |
| **4** | `chart_power` | `visualization` | Interactive Chart.js BI visualizations (Bar, Line, Doughnut, Distribution) | **`charts_dashboard.html`** |
| **5** | `data_bug_doctor` | `data_quality` | Detects absent/null fields and two-sided IQR outliers; logs numeric median imputation separately from observed values | **`repaired_data.json`** |
| **6** | `ui_ux_designer` | `design_ui` | Data-driven UI/UX architecture, Design Tokens, filters & runnable prototype app | **`ui_prototype.html`** |
| **7** | `project_improver` | `engineering` | 1-on-1 Reference Project Gap Matrix + prioritized **`P0/P1/P2`** engineering backlog | `insights.md`, `analysis.json` |
| **8** | `slide_deck_builder` | `presentation` | 5–10 slide executive deck with keyboard arrow navigation (`←` / `→`) | **`slide_deck.html`** |
| **9** | `competitor_intel` | `strategy` | Competitive Battlecard & 4-quadrant **SWOT Matrix** | `insights.md` |
| **10** | `seo_content_strategist` | `strategy` | High-frequency keyword clusters, content gaps & editorial topic pillars | `insights.md` |
| **11** | `knowledge_graph_rag` | `analytics` | Mermaid Entity-Topic Knowledge Graph (`flowchart LR`) + grounded RAG Q&A pairs | `insights.md` |
| **12** | `automation_alert_rules` | `engineering` | Automated threshold & schema-drift monitoring rules for Cron/Webhooks | **`alert_rules.json`** |
| **+N** | *Custom Skills* | `custom` | Create and save reusable custom skills via Web UI (`+ Skill`), REST API, or MCP | `.analyst_data/custom_skills.json` |

### 3. 5-Stage Closed-Loop Architecture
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

### 4. Standalone Web UI Workbench & Real-Time Progress Monitor
- **Overall Progress Bar (`0%` $\rightarrow$ `100%`)** & **6-Stage Visual Pipeline Stepper** (`1. Scrape Data` $\rightarrow$ `2. Buffer Clean` $\rightarrow$ `3. Coordinator` $\rightarrow$ `4. Multi-Skills` $\rightarrow$ `5. Verifier` $\rightarrow$ `6. Publish`).
- **Live Progress & Stage Log Console** streamed over WebSocket with stage/skill filtering.
- **Standalone Task History Switcher** to monitor and switch between multiple jobs.

---

## Installation & Independent Configuration

```bash
cd analyst_agent

# Configure optional LLM API Key (leave unset for 0-API-Key deterministic_only mode)
cp .env.example .env
```

All settings in `.env` use the independent `ANALYST_` prefix (`ANALYST_LLM_MODEL`, `ANALYST_DATA_DIR`, `ANALYST_OUTPUT_DIR`, `ANALYST_SCRAPER_OUTPUT_DIR`).

---

## Usage

### 1. Standalone Web UI Workbench (Port `8001`)
Runs independently alongside `scraper-agent` (which uses port `8000`):
```bash
../scraper_agent/.venv/bin/analyst-agent serve --port 8001
```
Open **`http://127.0.0.1:8001`** in your browser.

### 2. CLI — Multi-Skill Analysis on Existing Data (`run`)
```bash
# List all 12+ built-in and custom skills
../scraper_agent/.venv/bin/analyst-agent skills

# List discovered scraper_agent job outputs
../scraper_agent/.venv/bin/analyst-agent list-scrape-jobs

# Run selected skills with Reference Project Gap Analysis
../scraper_agent/.venv/bin/analyst-agent run \
  --source ../scraper_agent/outputs/<job_id> \
  --skills executive_report,trend_analysis,forecast_prediction,chart_power,data_bug_doctor,ui_ux_designer,project_improver,slide_deck_builder \
  --scenario-metric price_num \
  --ref-project ../scraper_agent \
  --goal "Phân tích xu hướng, vẽ biểu đồ, làm slide, thiết kế UI và đề xuất cải tiến"

# Or run all 12+ skills at once and output JSON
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
  --goal "Cào dữ liệu, phân tích xu hướng, làm slide và đề xuất cải tiến" \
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
        goal="Phân tích xu hướng và đề xuất cải tiến",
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
        goal="Cào bảng giá và đối chiếu với project hiện tại",
        reference_project_path="../scraper_agent",
    )
)
```

---

## Integrity, errors and HTTP access

- `mode="llm"` requires credentials. `auto` without credentials switches to deterministic processing with an explicit warning. Stage fallbacks, rejected records and scrape failures are included in reports; a partially successful pipeline returns `completed_with_warnings`.
- Malformed JSONL rows are counted with line numbers. An input with no usable records fails. After deep rescraping, derived numeric values, statistics, coverage and content hashes are recomputed; previous values and the retrieval source remain in `_meta.enrichment_history`.
- `forecast_prediction` is retained as a compatible skill ID for **descriptive scenario bounds**. Select `--scenario-metric price_num` (or `scenario_metric` in Python/REST/MCP). Identifier fields are excluded. Without an eligible metric, the skill reports why it cannot run; it invents no probabilities or future values.
- Data Bug Doctor records each imputed value and its original presence/value in `_meta.repairs`. Outliers are flagged for source review, not reported as source-verified repairs.
- Open the local workbench at `/` to establish an HttpOnly browser session. API, WebSocket and output requests require that session or a configured token. Cross-origin requests and unapproved Host headers are rejected.
- HTTP file access defaults to uploaded data, analyst outputs and the configured scraper output directory. Approve additional directories through JSON arrays in `ANALYST_ALLOWED_SOURCE_ROOTS` and `ANALYST_ALLOWED_REFERENCE_ROOTS`. Reference project directories are not implicitly approved. Symlink escapes and hidden paths are rejected. These HTTP restrictions do not change trusted local CLI/SDK/stdio MCP access.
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
