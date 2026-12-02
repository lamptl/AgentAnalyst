from __future__ import annotations

import csv
import html as html_lib
import json
import re
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import quote

from analyst_agent.config.models import AnalysisReport, EvidenceRef
from analyst_agent.security import safe_source_url
from analyst_agent.skills_engine.data_profiles import detect_dataset_profile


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

    @staticmethod
    def _render_inline_html(text: str) -> str:
        """Safely render inline Markdown (links, bold, code) from already-raw text with full HTML escaping."""
        esc = html_lib.escape
        # Extract markdown links first so URLs are sanitized via safe_source_url
        tokens: List[str] = []

        def _repl_link(m: re.Match[str]) -> str:
            label = esc(m.group(1))
            href = esc(safe_source_url(m.group(2)))
            idx = len(tokens)
            tokens.append(f'<a href="{href}" target="_blank" class="cite-pill">{label}</a>')
            return f"@@LINK{idx}@@"

        escaped = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _repl_link, text)
        escaped = esc(escaped)
        escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
        escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
        for idx, html_tok in enumerate(tokens):
            escaped = escaped.replace(f"@@LINK{idx}@@", html_tok)
        return escaped

    @classmethod
    def _render_markdown_safe_html(cls, md_text: str) -> str:
        """Convert skill Markdown into clean, XSS-safe HTML (headings, tables, lists, code blocks, paragraphs)."""
        if not md_text:
            return ""
        lines = md_text.splitlines()
        out: List[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue
            # Fenced code block
            if stripped.startswith("```"):
                lang = html_lib.escape(stripped[3:].strip())
                code_lines: List[str] = []
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    code_lines.append(html_lib.escape(lines[i]))
                    i += 1
                i += 1
                out.append(f'<pre class="code-block" data-lang="{lang}"><code>' + "\n".join(code_lines) + "</code></pre>")
                continue
            # Headings
            m_hdr = re.match(r"^(#{1,4})\s+(.*)$", stripped)
            if m_hdr:
                level = min(len(m_hdr.group(1)) + 1, 5)
                out.append(f"<h{level}>{cls._render_inline_html(m_hdr.group(2))}</h{level}>")
                i += 1
                continue
            # Horizontal rule
            if stripped == "---":
                out.append("<hr>")
                i += 1
                continue
            # Markdown table
            if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:\-|]+\|?$", lines[i + 1].strip()):
                headers = [c.strip() for c in stripped.strip("|").split("|")]
                i += 2
                rows_html: List[str] = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                    rows_html.append("<tr>" + "".join(f"<td>{cls._render_inline_html(c)}</td>" for c in cells) + "</tr>")
                    i += 1
                th_html = "".join(f"<th>{cls._render_inline_html(h)}</th>" for h in headers)
                out.append(f"<table><thead><tr>{th_html}</tr></thead><tbody>{''.join(rows_html)}</tbody></table>")
                continue
            # Bullet list
            if re.match(r"^[-*]\s+", stripped):
                items_html: List[str] = []
                while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                    item_txt = re.sub(r"^\s*[-*]\s+", "", lines[i])
                    items_html.append(f"<li>{cls._render_inline_html(item_txt)}</li>")
                    i += 1
                out.append("<ul>" + "".join(items_html) + "</ul>")
                continue
            # Paragraph
            out.append(f"<p>{cls._render_inline_html(stripped)}</p>")
            i += 1
        return "\n".join(out)

    @classmethod
    def _write_markdown(cls, report: AnalysisReport, path: Path) -> None:
        b = report.buffer_summary
        v = report.verification
        profile = detect_dataset_profile(report.enriched_items, b, report.goal)
        diagnostics = (
            [f"- {warning}" for warning in report.warnings]
            + [f"- Unchecked: {section}" for section in v.unchecked_sections]
            + [f"- Goal gap: {gap}" for gap in v.goal_gaps]
            + [f"- Integrity issue: {issue}" for issue in v.invalid_citations + v.ungrounded_claims + v.missing_dimensions + v.metric_errors]
        )

        lines = [
            f"# Data Analysis & Improvement Report: `{report.analysis_id}`",
            "",
            f"- **Detected Data Type:** {profile.label} (`{profile.profile_type}`)",
            f"- **Goal:** {report.goal} (`{report.goal_type.value}`)",
            f"- **Mode:** `{report.effective_mode}` (Model: `{report.llm_model or '0-token-deterministic'}`)",
            f"- **Mechanical Integrity Status:** `{'PASSED' if v.passed else 'WARNING'}` (Score: **{v.score}/100**, Citations Verified: {v.valid_citations_count}/{v.total_citations_checked}, Self-Healing Rounds: {report.self_healing_rounds_used})",
            f"- **Source Jobs:** {', '.join(b.source_job_ids) or '-'}",
            f"- **Records Processed:** {b.unique_items_count} unique (from {b.raw_items_count} raw, {b.duplicates_removed} duplicates removed)",
            "",
            f"**Verification scope:** {v.scope}",
            f"**Goal completion:** `{v.goal_status}`. The integrity score does not measure task completion.",
            "",
        ]
        if profile.goal_mismatch_warning:
            lines.extend([f"> **Note:** {profile.goal_mismatch_warning}", ""])

        lines.extend([
            "## 1. Executive Summary",
            "",
            report.executive_summary,
            "",
        ])

        clean_cov = {k: val for k, val in b.field_coverage.items() if not k.endswith("_num")}
        if b.numeric_stats or clean_cov:
            lines.extend(["## 2. Dataset Profile & Quantitative Telemetry", ""])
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
            elif clean_cov:
                lines.extend(["| Field | Completeness (%) |", "| :--- | :---: |"])
                for fname, pct in clean_cov.items():
                    lines.append(f"| `{fname}` | {pct}% |")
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
                        f"- **Evidence status:** {a.verification_status}",
                        f"- **Matched source excerpts:** {', '.join(a.code_references) or 'Not available'}",
                        f"- **Investigation hypothesis (unverified):** {a.hypothesis or 'Not established'}",
                        f"- **Grounded Evidence:** {cls._format_citations_md(a.evidence)}",
                        "",
                    ]
                )

        if report.skill_results:
            lines.extend(["## 7. Multi-Skill Specialized Outputs", ""])
            for idx, (sid, sk) in enumerate(report.skill_results.items(), start=1):
                lines.extend(
                    [
                        f"### 7.{idx}. {sk.skill_name} (`{sid}`) — `{sk.applicability}`",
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

        if diagnostics:
            lines.extend([
                "---",
                "",
                "## Appendix: Verification Details, Warnings & Limitations",
                "",
                f"<details><summary>Show technical diagnostics ({len(diagnostics)} items)</summary>",
                "",
                *diagnostics,
                "",
                "</details>",
                "",
            ])

        path.write_text("\n".join(lines), encoding="utf-8")

    @classmethod
    def _write_html(cls, report: AnalysisReport, path: Path) -> None:
        esc = html_lib.escape
        b = report.buffer_summary
        v = report.verification
        profile = detect_dataset_profile(report.enriched_items, b, report.goal)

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
        clean_cov = {k: val for k, val in b.field_coverage.items() if not k.endswith("_num")}
        cov_rows = "".join(
            f"<tr><td><code>{esc(k)}</code></td><td>{val}%</td></tr>" for k, val in clean_cov.items()
        )
        stats_table = (
            f"<table><thead><tr><th>Metric</th><th>Count</th><th>Min</th><th>Max</th><th>Mean</th><th>Median</th><th>IQR</th></tr></thead><tbody>{stats_rows}</tbody></table>"
            if stats_rows
            else (
                f"<table><thead><tr><th>Field</th><th>Completeness (%)</th></tr></thead><tbody>{cov_rows}</tbody></table>"
                if cov_rows
                else "<p>No numeric columns detected.</p>"
            )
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
            f"<p><strong>Evidence status:</strong> {esc(a.verification_status)}. Source excerpts: {esc(', '.join(a.code_references) or 'Not available')}</p>"
            f"<p><strong>Investigation hypothesis (unverified):</strong> {esc(a.hypothesis or 'Not established')}</p>"
            f'<div class="meta-line">Impact: {esc(a.expected_impact)} | Evidence: {_ev_links_html(a.evidence)}</div>'
            f"</div>"
            for a in report.action_items
        )

        diagnostics = (report.warnings + v.invalid_citations + v.ungrounded_claims + v.missing_dimensions + v.metric_errors
                       + [f"Unchecked: {section}" for section in v.unchecked_sections]
                       + [f"Goal completion: {v.goal_status}. Integrity is not a task-completion score."]
                       + [f"Goal gap: {gap}" for gap in v.goal_gaps])
        diagnostics_html = "".join(f"<li>{esc(message)}</li>" for message in diagnostics)
        mismatch_banner = (
            f'<div class="notice-banner"><strong>Note:</strong> {esc(profile.goal_mismatch_warning)}</div>'
            if profile.goal_mismatch_warning
            else ""
        )
        skills_html = "".join(
            f"<section class='panel'>"
            f"<div class='finding-hdr'><h2>{esc(skill.skill_name)}</h2><span class='badge'>{esc(skill.applicability)}</span></div>"
            f"<p class='skill-summary'>{esc(skill.summary)}</p>"
            f"<div class='skill-body'>{cls._render_markdown_safe_html(skill.markdown_content)}</div>"
            f"</section>"
            for skill in report.skill_results.values()
        )
        doc = f"""<!DOCTYPE html>
<html lang="{esc(profile.language)}">
<head>
<meta charset="utf-8">
<title>Analyst Report - {esc(report.analysis_id)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; margin: 2rem auto; max-width: 1120px; color: #0f172a; background: #f8fafc; line-height: 1.6; padding: 0 1rem; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 1rem; margin: 1.25rem 0; }}
  .card {{ background: #fff; padding: 1rem; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.07); }}
  .card .label {{ font-size: 0.78rem; color: #64748b; text-transform: uppercase; }}
  .card .val {{ font-size: 1.25rem; font-weight: 700; margin-top: 0.25rem; }}
  .panel {{ background: #fff; padding: 1.25rem 1.5rem; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.07); margin-bottom: 1.25rem; }}
  .notice-banner {{ background: #fffbeb; border: 1px solid #fcd34d; color: #92400e; padding: 0.9rem 1.1rem; border-radius: 10px; margin-bottom: 1.25rem; }}
  .skill-summary {{ color: #334155; font-weight: 500; }}
  .skill-body h2, .skill-body h3, .skill-body h4 {{ margin-top: 1rem; margin-bottom: 0.5rem; color: #0f172a; }}
  .code-block {{ background: #0f172a; color: #e2e8f0; padding: 0.9rem 1rem; border-radius: 8px; overflow-x: auto; font-size: 0.85rem; }}
  details.diag-box {{ background: #fff; padding: 1rem 1.25rem; border-radius: 10px; box-shadow: 0 1px 3px rgba(0,0,0,0.07); margin-top: 1.5rem; }}
  details.diag-box summary {{ cursor: pointer; font-weight: 600; color: #334155; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.07); margin-bottom: 1.25rem; }}
  th, td {{ padding: 0.65rem 0.9rem; text-align: left; border-bottom: 1px solid #e2e8f0; font-size: 0.9rem; }}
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
  <p><strong>Data Type:</strong> {esc(profile.label)} | <strong>Goal:</strong> {esc(report.goal)} | <strong>Mode:</strong> <code>{esc(report.effective_mode)}</code></p>
  {mismatch_banner}
  <div class="cards">
    <div class="card"><div class="label">Unique Records</div><div class="val">{b.unique_items_count}</div></div>
    <div class="card"><div class="label">Source Domains</div><div class="val">{len(b.domains_distribution)}</div></div>
    <div class="card"><div class="label">Integrity Score</div><div class="val">{v.score}/100</div></div>
    <div class="card"><div class="label">Citations Verified</div><div class="val">{v.valid_citations_count}/{v.total_citations_checked}</div></div>
    <div class="card"><div class="label">Action Items</div><div class="val">{len(report.action_items)}</div></div>
  </div>
  <div class="panel"><h2>1. Executive Summary</h2><p>{esc(report.executive_summary)}</p></div>
  <h2>2. Dataset Profile &amp; Quantitative Telemetry</h2>
  {stats_table}
  <h2>3. Grounded Trends &amp; Patterns</h2>
  {trends_html}
  <h2>4. Gap Comparison Matrix</h2>
  <table><thead><tr><th>Dimension</th><th>Scraped / Market State</th><th>Reference Project State</th><th>Severity</th><th>Evidence</th></tr></thead><tbody>{gaps_rows}</tbody></table>
  <h2>5. Prioritized Improvement Backlog</h2>
  {actions_html}
  <h2>6. Multi-Skill Outputs</h2>
  {skills_html}
  <details class="diag-box">
    <summary>Verification Scope, Warnings &amp; Technical Diagnostics ({len(diagnostics)} items)</summary>
    <p>{esc(v.scope)}</p>
    <p>Integrity checks: {'PASSED' if v.passed else 'WARNING'}. This score is not a confidence estimate.</p>
    <ul>{diagnostics_html}</ul>
  </details>
</body>
</html>"""
        path.write_text(doc, encoding="utf-8")
