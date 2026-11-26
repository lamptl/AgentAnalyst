# AI Web Scraping & Multi-Skill Data Analysis Agents Workspace

This workspace contains two independent, interoperable AI Agent systems following a **5-Stage Closed-Loop Multi-Agent Architecture**:

| Agent Package | Role | Web UI Port | CLI Binary | MCP Server Binary | Docs |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **[scraper_agent](scraper_agent/README.md)** | **Stage 1 (Outer Loop Ingestion):** Playwright Browser Scraping Agent with HITL Auth, Smart Pagination, Hybrid/0-Key Extraction & Mandatory `_meta.source_url` Provenance | `http://127.0.0.1:8000` | `scraper-agent` | `scraper-agent-mcp` | [scraper_agent/README.md](scraper_agent/README.md) |
| **[analyst_agent](analyst_agent/README.md)** | **Stages 1B–5 (Refinery, Coordinator, 12+ Multi-Skills, Reference Project Comparator & Grounding Verifier):** Processes scraped outputs, embedded `+` scrape configs, or external `.json`/`.csv`/`.jsonl`/`.md` files | `http://127.0.0.1:8001` | `analyst-agent` | `analyst-agent-mcp` | [analyst_agent/README.md](analyst_agent/README.md) |

---

## Quick Start

### 1. Launch Both Standalone Web UI Workbenches
```bash
# Terminal 1: Web Scraper Agent UI (Port 8000)
./scraper_agent/.venv/bin/scraper-agent serve --port 8000

# Terminal 2: Data Analyst & Multi-Skill Workbench UI (Port 8001)
./scraper_agent/.venv/bin/analyst-agent serve --port 8001
```

### 2. Run End-to-End via CLI (Scrape $\rightarrow$ Multi-Skill Analyze $\rightarrow$ Verify $\rightarrow$ Publish)
```bash
./scraper_agent/.venv/bin/analyst-agent pipeline \
  --url "https://books.toscrape.com/" \
  --skills executive_report,trend_analysis,forecast_prediction,chart_power,data_bug_doctor,ui_ux_designer,project_improver,slide_deck_builder \
  --scenario-metric price_num \
  --ref-project ./scraper_agent \
  --goal "Phân tích xu hướng giá, vẽ biểu đồ, làm slide, thiết kế UI và đề xuất cải tiến" \
  --max-pages 2
```

### 3. Run Test Suites
```bash
# Test scraper_agent (18 tests)
./scraper_agent/.venv/bin/pytest scraper_agent/tests -v

# Test analyst_agent (pipeline, integrity, security and browser regressions)
./scraper_agent/.venv/bin/pytest analyst_agent/tests -v
```
