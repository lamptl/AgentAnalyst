from __future__ import annotations

import csv
import html as html_lib
import json
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import quote

from analyst_agent.config.models import AnalysisReport, EvidenceRef
from analyst_agent.security import safe_source_url


class ReportPublisher:
    """Exports verified `AnalysisReport` to JSON, Markdown (with clickable _meta.source_url citations), and HTML."""

    @staticmethod
    def _format_citations_md(evidence: List[EvidenceRef]) -> str:
        if not evidence:
            return "_No citation_"
        links = [
            f"[Item #{ev.item_index}]({safe_source_url(ev.source_url)})"
            + (f" (`{ev.content_hash[:8]}`)" if ev.content_hash else "")
            for ev in evidence
        ]
        return ", ".join(links)

    @classmethod
    def publish(
        cls,
        report: AnalysisReport,
        output_dir: Path,
        formats: List[str],
    ) -> Dict[str, str]:
        output_dir.mkdir(parents=True, exist_ok=True)
        exported: Dict[str, str] = {}

        if "json" in formats:
            exported["json"] = str(output_dir / "analysis.json")
        if "markdown" in formats:
            exported["markdown"] = str(output_dir / "insights.md")
        if "html" in formats:
            exported["html"] = str(output_dir / "insights.html")
        if "csv" in formats:
            exported["csv"] = str(output_dir / "enriched_data.csv")

        # Merge any standalone skill artifacts (e.g. charts_dashboard.html, slide_deck.html, ui_prototype.html)
        for sk_res in report.skill_results.values():
            for art_key, art_path in sk_res.artifact_files.items():
                exported[art_key] = art_path

        report.output_dir = str(output_dir)
        report.exported_files = exported
        report.exported_urls = {
            key: f"/outputs/{quote(output_dir.name)}/{quote(str(Path(path).resolve().relative_to(output_dir.resolve())))}"
            for key, path in exported.items()
        }

        if "csv" in formats:
            cls._write_csv(report.enriched_items, output_dir / "enriched_data.csv")
        if "markdown" in formats:
            cls._write_markdown(report, output_dir / "insights.md")
        if "html" in formats:
            cls._write_html(report, output_dir / "insights.html")
        if "json" in formats:
            (output_dir / "analysis.json").write_text(
                json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        return exported

    @staticmethod
    def _write_csv(items: List[Dict[str, Any]], path: Path) -> None:
        if not items:
            path.write_text("", encoding="utf-8")
            return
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

    @classmethod
    def _write_markdown(cls, report: AnalysisReport, path: Path) -> None:
        b = report.buffer_summary
        v = report.verification
        lines = [
            f"# Data Analysis & Improvement Report: `{report.analysis_id}`",
            "",
            f"- **Goal:** {report.goal} (`{report.goal_type.value}`)",
            f"- **Mode:** `{report.effective_mode}` (Model: `{report.llm_model or '0-token-deterministic'}`)",
            f"- **Mechanical Integrity Status:** `{'PASSED' if v.passed else 'WARNING'}` (Score: **{v.score}/100**, Citations Verified: {v.valid_citations_count}/{v.total_citations_checked}, Self-Healing Rounds: {report.self_healing_rounds_used})",
            f"- **Source Jobs:** {', '.join(b.source_job_ids) or '-'}",
            f"- **Records Processed:** {b.unique_items_count} unique (from {b.raw_items_count} raw, {b.duplicates_removed} duplicates removed)",
            "",
            f"**Verification scope:** {v.scope}",
            "",
            "**Warnings and limitations:**",
            *[f"- {warning}" for warning in report.warnings],
            *[f"- Unchecked: {section}" for section in v.unchecked_sections],
            *[f"- Integrity issue: {issue}" for issue in v.invalid_citations + v.ungrounded_claims + v.missing_dimensions + v.metric_errors],
            "",
            "## 1. Executive Summary",
            "",
            report.executive_summary,
            "",
            "## 2. Stage 1 Mechanical Telemetry & Quantitative Profile",
            "",
        ]

        if b.numeric_stats:
            lines.extend(
                [
                    "| Field | Count | Min | Max | Mean | Median | IQR (P25 - P75) |",
                    "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                ]
            )
            for fname, st in b.numeric_stats.items():
                lines.append(
                    f"| `{fname}` | {st.count} | {st.min} | {st.max} | {st.mean} | {st.median} | {st.p25} – {st.p75} |"
                )
            lines.append("")

        if report.reference_project:
            rp = report.reference_project
            lines.extend(
                [
                    f"## 3. Reference Project Context: `{rp.name}`",
                    "",
                    f"- **Path / URL:** `{rp.path_or_url or '-'}`",
                    f"- **Tech Stack:** {', '.join(rp.tech_stack) or 'General'}",
                    f"- **Summary:** {rp.summary}",
                    "",
                ]
            )

        lines.extend(["## 4. Key Trends, Patterns & Anomalies (Grounded in `_meta.source_url`)", ""])
        for idx, t in enumerate(report.trends, start=1):
            lines.extend(
                [
                    f"### 4.{idx}. [{t.category.upper()}] {t.title} *(Impact: {t.impact_level})*",
                    f"- **Analysis:** {t.description}",
                    f"- **Quantitative Support:** `{t.metric_support or 'N/A'}`",
                    f"- **Source Evidence:** {cls._format_citations_md(t.evidence)}",
                    "",
                ]
            )

        if report.gap_matrix:
            lines.extend(
                [
                    "## 5. Benchmark & Gap Comparison Matrix",
                    "",
                    "| Dimension | Scraped / Market State | Reference Project State | Severity | Evidence |",
                    "| :--- | :--- | :--- | :--- | :--- |",
                ]
            )
            for g in report.gap_matrix:
                lines.append(
                    f"| **{g.dimension}** | {g.market_or_scraped_state} | {g.reference_project_state or '-'} | `{g.gap_severity}` | {cls._format_citations_md(g.evidence)} |"
                )
            lines.append("")

        if report.action_items:
            lines.extend(["## 6. Prioritized Improvement Backlog (Action Items)", ""])
            for idx, a in enumerate(report.action_items, start=1):
                lines.extend(
                    [
                        f"### [{a.priority}] {idx}. {a.title}",
                        f"- **Target Module / Area:** `{a.target_module_or_area or 'General'}`",
                        f"- **Rationale:** {a.rationale}",
                        f"- **Proposed Action:** {a.proposed_action}",
                        f"- **Expected Impact:** {a.expected_impact}",
                        f"- **Grounded Evidence:** {cls._format_citations_md(a.evidence)}",
                        "",
                    ]
                )

        if report.skill_results:
            lines.extend(["## 7. Multi-Skill Specialized Outputs", ""])
            for idx, (sid, sk) in enumerate(report.skill_results.items(), start=1):
                lines.extend(
                    [
                        f"### 7.{idx}. {sk.skill_name} (`{sid}`)",
                        f"- **Summary:** {sk.summary}",
                        "",
                        sk.markdown_content,
                        "",
                    ]
                )
                if sk.artifact_files:
                    lines.append(
                        "- **Artifacts:** "
                        + ", ".join(f"`{k}`: `{v}`" for k, v in sk.artifact_files.items())
                    )
                    lines.append("")

        path.write_text("\n".join(lines), encoding="utf-8")

    @classmethod
    def _write_html(cls, report: AnalysisReport, path: Path) -> None:
        esc = html_lib.escape
        b = report.buffer_summary
        v = report.verification

        def _ev_links_html(ev_list: List[EvidenceRef]) -> str:
            return " ".join(
                f'<a href="{esc(safe_source_url(ev.source_url))}" target="_blank" class="cite-pill">Item #{ev.item_index}</a>'
                for ev in ev_list
            )

        stats_rows = "".join(
            f"<tr><td><code>{esc(st.field_name)}</code></td><td>{st.count}</td><td>{st.min}</td>"
            f"<td>{st.max}</td><td>{st.mean}</td><td>{st.median}</td><td>{st.p25} – {st.p75}</td></tr>"
            for st in b.numeric_stats.values()
        )
        stats_table = (
            f"<table><thead><tr><th>Metric</th><th>Count</th><th>Min</th><th>Max</th><th>Mean</th><th>Median</th><th>IQR</th></tr></thead><tbody>{stats_rows}</tbody></table>"
            if stats_rows
            else "<p>No numeric columns detected.</p>"
        )

        trends_html = "".join(
            f'<div class="finding-card">'
            f'<div class="finding-hdr"><span class="badge">{esc(t.category)}</span> <strong>{esc(t.title)}</strong> '
            f'<span class="impact">Impact: {esc(t.impact_level)}</span></div>'
            f"<p>{esc(t.description)}</p>"
            f'<div class="meta-line">Support: <code>{esc(t.metric_support or "N/A")}</code> | Evidence: {_ev_links_html(t.evidence)}</div>'
            f"</div>"
            for t in report.trends
        )

        gaps_rows = "".join(
            f"<tr><td><strong>{esc(g.dimension)}</strong></td><td>{esc(g.market_or_scraped_state)}</td>"
            f"<td>{esc(g.reference_project_state or '-')}</td><td><span class='badge'>{esc(g.gap_severity)}</span></td>"
            f"<td>{_ev_links_html(g.evidence)}</td></tr>"
            for g in report.gap_matrix
        )

        actions_html = "".join(
            f'<div class="finding-card">'
            f'<div class="finding-hdr"><span class="prio prio-{esc(a.priority)}">{esc(a.priority)}</span> '
            f"<strong>{esc(a.title)}</strong> <code>{esc(a.target_module_or_area or 'General')}</code></div>"
            f"<p><strong>Rationale:</strong> {esc(a.rationale)}</p>"
            f"<p><strong>Action:</strong> {esc(a.proposed_action)}</p>"
            f'<div class="meta-line">Impact: {esc(a.expected_impact)} | Evidence: {_ev_links_html(a.evidence)}</div>'
            f"</div>"
            for a in report.action_items
        )

        diagnostics = (report.warnings + v.invalid_citations + v.ungrounded_claims + v.missing_dimensions + v.metric_errors
                       + [f"Unchecked: {section}" for section in v.unchecked_sections])
        diagnostics_html = "".join(f"<li>{esc(message)}</li>" for message in diagnostics)
        skills_html = "".join(
            f"<section class='panel'><h2>{esc(skill.skill_name)}</h2><p>{esc(skill.summary)}</p>"
            f"<pre style='white-space:pre-wrap'>{esc(skill.markdown_content)}</pre></section>"
            for skill in report.skill_results.values()
        )
        doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Analyst Report - {esc(report.analysis_id)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 2rem auto; max-width: 1120px; color: #0f172a; background: #f8fafc; line-height: 1.5; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; margin: 1.25rem 0; }}
  .card {{ background: #fff; padding: 1rem; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.07); }}
  .card .label {{ font-size: 0.78rem; color: #64748b; text-transform: uppercase; }}
  .card .val {{ font-size: 1.35rem; font-weight: 700; margin-top: 0.25rem; }}
  .panel {{ background: #fff; padding: 1.25rem 1.5rem; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.07); margin-bottom: 1.25rem; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.07); margin-bottom: 1.5rem; }}
  th, td {{ padding: 0.75rem 1rem; text-align: left; border-bottom: 1px solid #e2e8f0; font-size: 0.9rem; }}
  th {{ background: #f1f5f9; font-weight: 600; }}
  .finding-card {{ background: #fff; padding: 1rem 1.25rem; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.07); margin-bottom: 0.9rem; border-left: 4px solid #2563eb; }}
  .finding-hdr {{ display: flex; align-items: center; gap: 0.6rem; flex-wrap: wrap; }}
  .badge {{ background: #e0e7ff; color: #1d4ed8; font-size: 0.75rem; padding: 0.15rem 0.5rem; border-radius: 999px; font-weight: 600; text-transform: uppercase; }}
  .prio {{ font-size: 0.78rem; padding: 0.15rem 0.55rem; border-radius: 6px; font-weight: 700; color: #fff; }}
  .prio-P0 {{ background: #dc2626; }} .prio-P1 {{ background: #d97706; }} .prio-P2 {{ background: #2563eb; }}
  .cite-pill {{ display: inline-block; background: #f1f5f9; color: #0369a1; text-decoration: none; font-size: 0.78rem; padding: 0.1rem 0.5rem; border-radius: 4px; border: 1px solid #bae6fd; }}
  .meta-line {{ font-size: 0.85rem; color: #475569; margin-top: 0.5rem; }}
</style>
</head>
<body>
  <h1>Data Analysis &amp; Improvement Report: <code>{esc(report.analysis_id)}</code></h1>
  <p><strong>Goal:</strong> {esc(report.goal)} | <strong>Mode:</strong> <code>{esc(report.effective_mode)}</code></p>
  <div class="cards">
    <div class="card"><div class="label">Unique Records</div><div class="val">{b.unique_items_count}</div></div>
    <div class="card"><div class="label">Source Domains</div><div class="val">{len(b.domains_distribution)}</div></div>
    <div class="card"><div class="label">Integrity Check Score</div><div class="val">{v.score}/100</div></div>
    <div class="card"><div class="label">Citations Verified</div><div class="val">{v.valid_citations_count}/{v.total_citations_checked}</div></div>
    <div class="card"><div class="label">Action Items</div><div class="val">{len(report.action_items)}</div></div>
  </div>
  <div class="panel"><h2>Verification scope and limitations</h2><p>{esc(v.scope)}</p><p>Integrity checks: {'PASSED' if v.passed else 'WARNING'}. This score is not a confidence estimate.</p><ul>{diagnostics_html}</ul></div>
  <div class="panel"><h2>1. Executive Summary</h2><p>{esc(report.executive_summary)}</p></div>
  <h2>2. Quantitative Profile (Stage 1 Buffer)</h2>
  {stats_table}
  <h2>3. Grounded Trends &amp; Patterns</h2>
  {trends_html}
  <h2>4. Gap Comparison Matrix</h2>
  <table><thead><tr><th>Dimension</th><th>Scraped / Market State</th><th>Reference Project State</th><th>Severity</th><th>Evidence</th></tr></thead><tbody>{gaps_rows}</tbody></table>
  <h2>5. Prioritized Improvement Backlog</h2>
  {actions_html}
  {skills_html}
</body>
</html>"""
        path.write_text(doc, encoding="utf-8")
