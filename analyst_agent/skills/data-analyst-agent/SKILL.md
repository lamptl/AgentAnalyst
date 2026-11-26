---
name: data-analyst-agent
description: Autonomous 5-Stage Closed-Loop Data Analyst & Multi-Skill Processing Agent skill. Use when an AI agent or user wants to process, clean, analyze, forecast, chart, repair, design UI prototypes, build slide decks, or compare scraped datasets (with _meta.source_url) against a Reference Project using 12+ combinable skills.
---

# Data Analyst & Multi-Skill Processing Agent Skill (`data-analyst-agent`)

Use this skill to delegate post-scrape data processing, multi-skill analytics, interactive charting, slide deck creation, UI prototyping, data repair, and Reference Project gap analysis to `analyst-agent` (CLI, MCP server, or Web Workbench).

## 12+ Built-in Combinable Data Processing Skills (`--skills`)
You can combine any number of skills on the **same data source**:
- `executive_report`: Executive KPI digest, domain distribution, and strategic summary.
- `trend_analysis`: Recurring patterns, topic clusters, and quantitative distributions.
- `forecast_prediction`: Descriptive P25 / median / P75 bounds; requires an explicit `scenario_metric` and does not predict future values or probabilities.
- `chart_power`: Interactive Chart.js BI visualizations + exports `charts_dashboard.html`.
- `data_bug_doctor`: Null/anomaly/outlier detection & auto-imputation + exports `repaired_data.json`.
- `ui_ux_designer`: Data-driven UI/UX architecture & tokens + exports runnable `ui_prototype.html`.
- `project_improver`: 1-on-1 Reference Project Gap Matrix + prioritized `P0/P1/P2` engineering backlog.
- `slide_deck_builder`: 5-to-10 slide executive presentation + exports interactive `slide_deck.html`.
- `competitor_intel`: Competitor Battlecard & 4-quadrant SWOT Matrix.
- `seo_content_strategist`: High-frequency keyword clusters & content pillar strategy.
- `knowledge_graph_rag`: Mermaid Entity-Topic Knowledge Graph + grounded RAG Q&A pairs.
- `automation_alert_rules`: Automated threshold & schema-drift monitoring rules (`alert_rules.json`).

## How to Invoke

### Option 1: End-to-End Task Manager Pipeline (Scrape URLs -> Run Multiple Skills -> Verify -> Publish)
```bash
/Users/lampt/Desktop/MyProject/Agent/scraper_agent/.venv/bin/analyst-agent pipeline \
  --url "https://news.ycombinator.com" \
  --skills "executive_report,trend_analysis,chart_power,slide_deck_builder,project_improver" \
  --ref-project "/Users/lampt/Desktop/MyProject/Agent/scraper_agent" \
  --goal "Analyze top tech trends, build charts & slides, and propose improvements" \
  --max-pages 2 \
  --json
```

### Option 2: Run Multiple Skills on Existing `data.json` / Scrape Job
```bash
/Users/lampt/Desktop/MyProject/Agent/scraper_agent/.venv/bin/analyst-agent run \
  --source "/Users/lampt/Desktop/MyProject/Agent/scraper_agent/outputs/<job_id>" \
  --skills "all" \
  --ref-project "/Users/lampt/Desktop/MyProject/Agent/scraper_agent" \
  --goal "Run full 12-skill suite on scraped dataset" \
  --json
```

### Option 3: Standalone Web UI Workbench (Real-Time Logs, Multi-Skill Picker, Chart Power & Slide Preview)
```bash
/Users/lampt/Desktop/MyProject/Agent/scraper_agent/.venv/bin/analyst-agent serve --port 8001
```
Opens `http://127.0.0.1:8001` (runs independently alongside `scraper-agent serve --port 8000`).

### Option 4: MCP Server (JSON-RPC 2.0 over stdio)
```bash
/Users/lampt/Desktop/MyProject/Agent/scraper_agent/.venv/bin/analyst-agent-mcp
```
Exposes `run_end_to_end_pipeline`, `analyze_scraped_data`, `list_data_skills`, `create_custom_data_skill`, and `list_available_scrape_jobs`.
