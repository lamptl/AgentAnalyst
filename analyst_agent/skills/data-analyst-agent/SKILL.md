---
name: data-analyst-agent
description: Autonomous 5-Stage Closed-Loop Data Analyst & Multi-Skill Processing Agent skill. Use when an AI agent or user wants to process, clean, analyze, forecast, chart, repair, design UI prototypes, build slide decks, or compare scraped datasets (with _meta.source_url) against a Reference Project using 13 combinable skills.
---

# Data Analyst Agent Skill (`data-analyst-agent`)

Use this skill to delegate post-scrape data processing, multi-skill analytics, interactive charting, slide deck creation, UI prototyping, data repair, and Reference Project gap analysis to `analyst-agent` (CLI, MCP server, or Web Workbench).

## Built-in data processing and repair skills (`--skills`)
You can combine any number of skills on the **same data source**:
- `executive_report`: Executive KPI digest, domain distribution, and strategic summary.
- `trend_analysis`: Recurring patterns, topic clusters, and quantitative distributions.
- `forecast_prediction`: Descriptive P25 / median / P75 bounds; requires an explicit `scenario_metric` and does not predict future values or probabilities.
- `chart_power`: Interactive Chart.js BI visualizations + exports `charts_dashboard.html`.
- `data_bug_doctor`: Null/anomaly/outlier detection & auto-imputation + exports `repaired_data.json`.
- `ui_ux_designer`: Data-driven UI/UX architecture & tokens + exports runnable `ui_prototype.html`.
- `project_improver`: Reference project gap analysis and a prioritized `P0/P1/P2` engineering backlog.
- `slide_deck_builder`: 5-to-10 slide executive presentation + exports interactive `slide_deck.html`.
- `competitor_intel`: Competitor Battlecard & 4-quadrant SWOT Matrix.
- `seo_content_strategist`: High-frequency keyword clusters & content pillar strategy.
- `knowledge_graph_rag`: Mermaid Entity-Topic Knowledge Graph + grounded RAG Q&A pairs.
- `automation_alert_rules`: Automated threshold & schema-drift monitoring rules (`alert_rules.json`).
- `isolated_bugfix`: Prepare code repairs and tests in an independent snapshot. Requires explicit `remediation` options; applying to the original project requires separate user approval. For execution and approval details, read [isolated-bugfix](../isolated-bugfix/SKILL.md).

## How to Invoke

Replace `<PATH_TO_VENV>` with the absolute path to the virtual environment containing `analyst-agent`, and `<PATH_TO_SCRAPER_REPO>` with the cloned `scraper_agent` directory.

### Option 1: End-to-End Task Manager Pipeline (Scrape URLs -> Run Multiple Skills -> Verify -> Publish)
```bash
<PATH_TO_VENV>/bin/analyst-agent pipeline \
  --url "https://news.ycombinator.com" \
  --skills "executive_report,trend_analysis,chart_power,slide_deck_builder,project_improver" \
  --ref-project "<PATH_TO_SCRAPER_REPO>" \
  --goal "Analyze top tech trends, build charts & slides, and propose improvements" \
  --max-pages 2 \
  --json
```

### Option 2: Run Multiple Skills on Existing `data.json` / Scrape Job
```bash
<PATH_TO_VENV>/bin/analyst-agent run \
  --source "<PATH_TO_SCRAPER_REPO>/outputs/<job_id>" \
  --skills "all" \
  --ref-project "<PATH_TO_SCRAPER_REPO>" \
  --goal "Run full 13-skill suite on scraped dataset" \
  --json
```

### Option 3: Standalone Web UI Workbench (Real-Time Logs, Multi-Skill Picker, Chart Power & Slide Preview)
```bash
<PATH_TO_VENV>/bin/analyst-agent serve --port 8001
```
Opens `http://127.0.0.1:8001` (runs independently alongside `scraper-agent serve --port 8000`).

### Option 4: MCP Server (JSON-RPC 2.0 over stdio)
```bash
<PATH_TO_VENV>/bin/analyst-agent mcp
# (Equivalent standalone entrypoint: <PATH_TO_VENV>/bin/analyst-agent-mcp)
```
Exposes `run_end_to_end_pipeline`, `analyze_scraped_data`, `list_data_skills`, `create_custom_data_skill`, `list_available_scrape_jobs`, `preview_repair_draft`, and `apply_repair_draft`.
