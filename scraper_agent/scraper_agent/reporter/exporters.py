from __future__ import annotations

import csv
import html as html_lib
import json
from pathlib import Path
from typing import Any, Dict, List

from scraper_agent.config.models import CrawlReport


def export_json(report: CrawlReport, path: Path) -> Path:
    path.write_text(
        json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def export_csv(items: List[Dict[str, Any]], path: Path) -> Path:
    if not items:
        path.write_text("", encoding="utf-8")
        return path
    fieldnames: List[str] = []
    seen = set()
    for row in items:
        for k in row.keys():
            if k not in seen:
                seen.add(k)
                fieldnames.append(k)
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in items:
            flat = {
                k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v)
                for k, v in row.items()
            }
            writer.writerow(flat)
    return path


def export_markdown_report(report: CrawlReport, path: Path) -> Path:
    t = report.telemetry
    lines = [
        f"# Scraping Report: `{report.job_id}`",
        "",
        f"- **Status:** `{report.status.value}`",
        f"- **Started:** {report.started_at.isoformat()}",
        f"- **Completed:** {report.completed_at.isoformat()}",
        f"- **Seed URLs:** {', '.join(report.seed_urls)}",
        f"- **Prompt:** {report.extraction_prompt}",
        "",
        "## Telemetry & Cost",
        "",
        "| Metric | Value |",
        "| :--- | :--- |",
        f"| Total Duration | {t.total_duration_s:.2f}s |",
        f"| Avg Page Duration | {t.avg_page_duration_s:.2f}s |",
        f"| Pages (Succeeded / Requested) | {t.pages_succeeded} / {t.pages_requested} |",
        f"| Items Extracted | {len(report.items)} |",
        f"| Cache Hits | {t.cache_hits} |",
        f"| Deterministic Hits | {t.deterministic_hits} |",
        f"| LLM Calls | {t.llm_calls} |",
        f"| Total Tokens | {t.total_tokens:,} (in: {t.prompt_tokens:,}, out: {t.completion_tokens:,}) |",
        f"| Estimated Cost | ${t.total_cost_usd:.6f} |",
        "",
    ]

    if report.auth_events:
        lines.extend(["## Authentication Events", ""])
        lines.extend([f"- {ev}" for ev in report.auth_events])
        lines.append("")

    if report.warnings:
        lines.extend(["## Warnings", ""])
        lines.extend([f"- {w}" for w in report.warnings])
        lines.append("")

    if report.errors:
        lines.extend(["## Errors", ""])
        lines.extend([f"- {e}" for e in report.errors])
        lines.append("")

    lines.extend(["## Pages Detail", "", "| # | URL | Status | Method | Items | Duration |", "| :--- | :--- | :--- | :--- | :--- | :--- |"])
    for p in report.pages:
        lines.append(
            f"| {p.page_index} | {p.url} | {'OK' if p.success else 'FAIL'} ({p.status_code or '-'}) | {p.extraction_method} | {p.items_count} | {p.duration_s:.2f}s |"
        )

    lines.extend(["", "## Sample Extracted Items (Top 10)", ""])
    lines.append("```json")
    lines.append(json.dumps(report.items[:10], indent=2, ensure_ascii=False))
    lines.append("```")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def export_html_report(report: CrawlReport, path: Path) -> Path:
    t = report.telemetry
    esc = html_lib.escape

    rows_html = ""
    for p in report.pages:
        badge = '<span class="ok">OK</span>' if p.success else '<span class="fail">FAIL</span>'
        rows_html += (
            f"<tr><td>{p.page_index}</td><td>{esc(p.url)}</td><td>{badge} ({p.status_code or '-'})</td>"
            f"<td>{esc(p.extraction_method)}</td><td>{p.items_count}</td><td>{p.duration_s:.2f}s</td></tr>"
        )

    items_preview = esc(json.dumps(report.items[:20], indent=2, ensure_ascii=False))
    warnings_html = "".join(f"<li>{esc(w)}</li>" for w in report.warnings) or "<li>None</li>"
    errors_html = "".join(f"<li>{esc(e)}</li>" for e in report.errors) or "<li>None</li>"

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Scraping Report - {esc(report.job_id)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 2rem auto; max-width: 1100px; color: #1e293b; background: #f8fafc; }}
  h1, h2 {{ color: #0f172a; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; margin: 1.5rem 0; }}
  .card {{ background: #fff; padding: 1rem; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }}
  .card .label {{ font-size: 0.8rem; color: #64748b; text-transform: uppercase; }}
  .card .val {{ font-size: 1.4rem; font-weight: 700; margin-top: 0.25rem; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }}
  th, td {{ padding: 0.75rem 1rem; text-align: left; border-bottom: 1px solid #e2e8f0; font-size: 0.9rem; }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  .ok {{ color: #15803d; font-weight: 600; }}
  .fail {{ color: #b91c1c; font-weight: 600; }}
  pre {{ background: #0f172a; color: #e2e8f0; padding: 1rem; border-radius: 10px; overflow-x: auto; max-height: 450px; }}
</style>
</head>
<body>
  <h1>Scraping Report: {esc(report.job_id)}</h1>
  <p><strong>Status:</strong> {esc(report.status.value)} | <strong>Prompt:</strong> {esc(report.extraction_prompt)}</p>
  <div class="cards">
    <div class="card"><div class="label">Items Extracted</div><div class="val">{len(report.items)}</div></div>
    <div class="card"><div class="label">Pages Succeeded</div><div class="val">{t.pages_succeeded} / {t.pages_requested}</div></div>
    <div class="card"><div class="label">Total Duration</div><div class="val">{t.total_duration_s:.2f}s</div></div>
    <div class="card"><div class="label">LLM / Det / Cache</div><div class="val">{t.llm_calls} / {t.deterministic_hits} / {t.cache_hits}</div></div>
    <div class="card"><div class="label">Total Tokens</div><div class="val">{t.total_tokens:,}</div></div>
    <div class="card"><div class="label">Est. Cost</div><div class="val">${t.total_cost_usd:.5f}</div></div>
  </div>
  <h2>Pages</h2>
  <table><thead><tr><th>#</th><th>URL</th><th>Status</th><th>Method</th><th>Items</th><th>Duration</th></tr></thead><tbody>{rows_html}</tbody></table>
  <h2>Warnings &amp; Errors</h2>
  <ul>{warnings_html}</ul><ul>{errors_html}</ul>
  <h2>Data Preview (Top 20)</h2>
  <pre>{items_preview}</pre>
</body>
</html>"""
    path.write_text(html_doc, encoding="utf-8")
    return path
