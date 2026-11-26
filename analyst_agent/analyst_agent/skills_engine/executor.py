from __future__ import annotations

import html as html_lib
import json
import re
from copy import deepcopy
import time
from collections import Counter
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from analyst_agent.config.models import (
    ActionItem,
    AnalystJobEvent,
    DatasetBufferSummary,
    EvidenceRef,
    GapComparisonItem,
    ReferenceProjectContext,
    SkillOutputResult,
    SkillSpec,
    TrendFinding,
)
from analyst_agent.security import script_json
from analyst_agent.skills_engine.registry import SkillRegistry
from analyst_agent.specialists.llm_client import AnalystLLMClient

EventEmitter = Callable[[AnalystJobEvent], Awaitable[None]]


class MultiSkillExecutor:
    """
    Executes any combination of Data Processing Skills on the same dataset buffer.
    Each skill produces grounded Markdown, structured data, optional Chart.js specs,
    and standalone HTML/JSON artifacts (e.g. `charts_dashboard.html`, `slide_deck.html`,
    `ui_prototype.html`, `repaired_data.json`).
    """

    def __init__(
        self,
        registry: Optional[SkillRegistry] = None,
        llm_client: Optional[AnalystLLMClient] = None,
        event_emitter: Optional[EventEmitter] = None,
    ) -> None:
        self._registry = registry or SkillRegistry()
        self._llm = llm_client
        self._emit_cb = event_emitter

    async def _emit(
        self,
        stage: str,
        event_type: str,
        message: str,
        level: str = "info",
        progress_pct: Optional[int] = None,
        **data: Any,
    ) -> None:
        if self._emit_cb is not None:
            await self._emit_cb(
                AnalystJobEvent(
                    stage=stage,
                    event_type=event_type,
                    level=level,  # type: ignore[arg-type]
                    progress_pct=progress_pct,
                    message=message,
                    data=data,
                )
            )

    @staticmethod
    def _sample_evidence(items: List[Dict[str, Any]], count: int = 3) -> List[EvidenceRef]:
        refs: List[EvidenceRef] = []
        for it in items[:count]:
            m = it.get("_meta") or {}
            refs.append(
                EvidenceRef(
                    item_index=int(m.get("item_index") or 1),
                    source_url=str(m.get("source_url") or "unknown://source"),
                    content_hash=m.get("content_hash"),
                    snippet=str(it.get("name") or it.get("title") or "")[:100] or None,
                )
            )
        return refs

    async def execute_all(
        self,
        selected_skill_ids: List[str],
        custom_skills: List[SkillSpec],
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        gap_matrix: List[GapComparisonItem],
        action_items: List[ActionItem],
        goal: str,
        output_dir: Path,
        ref_project: Optional[ReferenceProjectContext] = None,
        use_llm: bool = True,
        scenario_metric: Optional[str] = None,
    ) -> Tuple[Dict[str, SkillOutputResult], int, float]:
        self._scenario_metric = scenario_metric
        skill_map = self._registry.get_map(extra_custom=custom_skills)
        unknown = set(selected_skill_ids) - set(skill_map)
        if unknown:
            raise ValueError(f"Unknown skill IDs: {', '.join(sorted(unknown))}")
        # Ensure all passed custom_skills are also included in execution order
        ordered_ids: List[str] = []
        for sid in selected_skill_ids + [cs.skill_id for cs in custom_skills]:
            if sid in skill_map and sid not in ordered_ids:
                ordered_ids.append(sid)

        if not ordered_ids:
            ordered_ids = ["executive_report", "trend_analysis", "chart_power", "project_improver"]

        output_dir.mkdir(parents=True, exist_ok=True)
        results: Dict[str, SkillOutputResult] = {}
        total_tokens = 0
        total_cost = 0.0

        for idx, sid in enumerate(ordered_ids, start=1):
            spec = skill_map[sid]
            t0 = time.monotonic()
            pct_start = 60 + int(((idx - 1) / max(1, len(ordered_ids))) * 35)
            pct_done = 60 + int((idx / max(1, len(ordered_ids))) * 35)
            await self._emit(
                stage=f"skill:{sid}",
                event_type="progress",
                message=f"[{idx}/{len(ordered_ids)}] Executing skill '{spec.name}' ({sid})...",
                progress_pct=pct_start,
                skill_id=sid,
                index=idx,
                total=len(ordered_ids),
            )

            res, tok, cost = await self._run_single_skill(
                spec=spec,
                items=items,
                buffer_summary=buffer_summary,
                trends=trends,
                gap_matrix=gap_matrix,
                action_items=action_items,
                goal=goal,
                output_dir=output_dir,
                ref_project=ref_project,
                use_llm=use_llm,
            )
            res.duration_s = round(time.monotonic() - t0, 2)
            res.tokens_used = tok
            results[sid] = res
            total_tokens += tok
            total_cost += cost

            await self._emit(
                stage=f"skill:{sid}",
                event_type="skill_done",
                level="success",
                progress_pct=pct_done,
                message=f"Completed skill '{spec.name}' in {res.duration_s:.2f}s ({len(res.artifact_files)} artifact(s)).",
                skill_id=sid,
                duration_s=res.duration_s,
                artifacts=res.artifact_files,
            )

        return results, total_tokens, total_cost

    async def _run_single_skill(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        gap_matrix: List[GapComparisonItem],
        action_items: List[ActionItem],
        goal: str,
        output_dir: Path,
        ref_project: Optional[ReferenceProjectContext],
        use_llm: bool,
    ) -> Tuple[SkillOutputResult, int, float]:
        sid = spec.skill_id
        # First build deterministic output & specialized artifacts (guaranteed 0-token baseline)
        det_res = self._build_deterministic_skill_output(
            spec=spec,
            items=items,
            buffer_summary=buffer_summary,
            trends=trends,
            gap_matrix=gap_matrix,
            action_items=action_items,
            goal=goal,
            output_dir=output_dir,
            ref_project=ref_project,
        )

        if not use_llm or self._llm is None or not items or sid == "forecast_prediction":
            return det_res, 0, 0.0

        # Enhance narrative & structured analysis via LLM when credentials are available
        compact_items = [
            {
                "item_index": it["_meta"]["item_index"],
                "source_url": it["_meta"]["source_url"],
                **{k: (v[:180] if isinstance(v, str) else v) for k, v in it.items() if k != "_meta"},
            }
            for it in items[:25]
        ]
        sys_prompt = (
            f"You are the '{spec.name}' Data Processing Skill Agent (category: {spec.category}).\n"
            f"Mission: {spec.system_instruction or spec.description}\n"
            "Every claim or recommendation MUST cite real `[Item #N](source_url)` from the dataset. "
            "Output valid JSON only."
        )
        user_prompt = (
            f"User Goal: {goal}\n"
            f"Reference Project: {ref_project.name if ref_project else 'None (Standalone)'}\n"
            f"Dataset Summary: {json.dumps(buffer_summary.model_dump(exclude={'url_index'}), ensure_ascii=False)}\n"
            f"Sample Items: {json.dumps(compact_items, ensure_ascii=False)}\n\n"
            "Return JSON object:\n"
            "{\n"
            '  "summary": "1-2 sentence executive takeaway for this skill",\n'
            '  "markdown_content": "Detailed, well-structured Markdown output with tables/lists and [Item #N](source_url) links",\n'
            '  "key_points": ["point 1", "point 2", "point 3"]\n'
            "}"
        )
        try:
            llm_call = await self._llm.complete_json(sys_prompt, user_prompt, timeout_s=30.0)
            data = llm_call.data
            narrative = "\n".join(str(data.get(key) or "") for key in ("summary", "markdown_content", "key_points"))
            links = re.findall(r"\[Item #([0-9]+)\]\(([^)]+)\)", narrative)
            lookup = {it["_meta"]["item_index"]: it["_meta"] for it in items}
            errors = []
            if not links:
                errors.append("LLM enhancement contains no checkable inline item citation.")
            for index, url in links:
                if int(index) not in lookup or lookup[int(index)]["source_url"] != url:
                    errors.append("LLM enhancement contains an invalid item/URL citation.")
            allowed_urls = {m["source_url"] for m in lookup.values()}
            if any(url not in allowed_urls for url in re.findall(r"\[[^\]]+\]\(([^)]+)\)", narrative)):
                errors.append("LLM enhancement contains an unsupported link.")
            if errors:
                det_res.warnings.append(f"Skill '{sid}' rejected its LLM enhancement; deterministic output retained.")
                det_res.verification_errors.extend(errors)
            else:
                det_res.narrative_origin = "llm"
                if data.get("summary"):
                    det_res.summary = str(data["summary"])
                if data.get("markdown_content"):
                    det_res.markdown_content = ("**LLM interpretation — meaning not independently verified.**\n\n"
                                                + str(data["markdown_content"]) + "\n\n---\n" + det_res.markdown_content)
                if data.get("key_points"):
                    det_res.structured_data["llm_key_points"] = data["key_points"]
            return det_res, llm_call.prompt_tokens + llm_call.completion_tokens, llm_call.cost_usd
        except Exception as exc:
            det_res.warnings.append(f"Skill '{sid}' used deterministic fallback ({type(exc).__name__}).")
            return det_res, 0, 0.0

    # =====================================================================
    # DETERMINISTIC & ARTIFACT GENERATORS FOR ALL 12+ SKILLS
    # =====================================================================
    def _build_deterministic_skill_output(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        gap_matrix: List[GapComparisonItem],
        action_items: List[ActionItem],
        goal: str,
        output_dir: Path,
        ref_project: Optional[ReferenceProjectContext],
    ) -> SkillOutputResult:
        sid = spec.skill_id
        ev = self._sample_evidence(items, count=3)

        if sid == "chart_power":
            return self._skill_chart_power(spec, items, buffer_summary, output_dir, ev)
        if sid == "forecast_prediction":
            return self._skill_forecast_prediction(spec, items, buffer_summary, trends, ev)
        if sid == "data_bug_doctor":
            return self._skill_data_bug_doctor(spec, items, buffer_summary, output_dir, ev)
        if sid == "ui_ux_designer":
            return self._skill_ui_ux_designer(spec, items, buffer_summary, output_dir, ev)
        if sid == "slide_deck_builder":
            return self._skill_slide_deck_builder(
                spec, items, buffer_summary, trends, gap_matrix, action_items, goal, output_dir, ref_project, ev
            )
        if sid == "competitor_intel":
            return self._skill_competitor_intel(spec, items, buffer_summary, trends, ref_project, ev)
        if sid == "seo_content_strategist":
            return self._skill_seo_content(spec, items, buffer_summary, ev)
        if sid == "knowledge_graph_rag":
            return self._skill_knowledge_graph_rag(spec, items, buffer_summary, trends, ev)
        if sid == "automation_alert_rules":
            return self._skill_automation_alerts(spec, items, buffer_summary, output_dir, ev)
        if sid == "project_improver":
            return self._skill_project_improver(spec, gap_matrix, action_items, ref_project, ev)
        if sid == "trend_analysis":
            return self._skill_trend_analysis(spec, trends, buffer_summary, ev)

        # Default / executive_report / custom skill
        return self._skill_executive_or_custom(spec, items, buffer_summary, trends, action_items, goal, ev)

    def _skill_chart_power(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        output_dir: Path,
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        charts: List[Dict[str, Any]] = []

        # Chart 1: Top Keywords Bar Chart
        if buffer_summary.top_keywords:
            kw_labels = [str(k["keyword"]) for k in buffer_summary.top_keywords[:10]]
            kw_counts = [int(k["count"]) for k in buffer_summary.top_keywords[:10]]
            charts.append(
                {
                    "chart_id": "chart_top_keywords",
                    "title": "Top 10 High-Frequency Keywords Across Dataset",
                    "type": "bar",
                    "labels": kw_labels,
                    "datasets": [{"label": "Frequency", "data": kw_counts, "backgroundColor": "#38bdf8"}],
                }
            )

        # Chart 2: Numeric Metric Comparison (Min /P25 / Median / Mean / P75 / Max)
        for fname, st in buffer_summary.numeric_stats.items():
            charts.append(
                {
                    "chart_id": f"chart_stat_{fname}",
                    "title": f"Quantitative Distribution Profile: {fname}",
                    "type": "bar",
                    "labels": ["Min", "P25", "Median", "Mean", "P75", "Max"],
                    "datasets": [
                        {
                            "label": fname,
                            "data": [st.min, st.p25, st.median, st.mean, st.p75, st.max],
                            "backgroundColor": ["#22c55e", "#38bdf8", "#6366f1", "#a855f7", "#f59e0b", "#ef4444"],
                        }
                    ],
                }
            )
            # Item-by-item line/bar series for the numeric field (top 20 items)
            item_labels = []
            item_vals = []
            for it in items[:20]:
                if isinstance(it.get(fname), (int, float)):
                    label = str(it.get("name") or it.get("title") or f"Item #{it['_meta']['item_index']}")[:24]
                    item_labels.append(label)
                    item_vals.append(float(it[fname]))
            if len(item_vals) >= 2:
                charts.append(
                    {
                        "chart_id": f"chart_series_{fname}",
                        "title": f"Item-by-Item Comparison: {fname} (Top {len(item_vals)} Records)",
                        "type": "line",
                        "labels": item_labels,
                        "datasets": [
                            {
                                "label": fname,
                                "data": item_vals,
                                "borderColor": "#38bdf8",
                                "backgroundColor": "rgba(56, 189, 248, 0.2)",
                            }
                        ],
                    }
                )

        # Chart 3: Sentiment / Category / Domain Breakdown
        sent_counts = Counter(str(it.get("_analysis", {}).get("sentiment") or "neutral") for it in items)
        charts.append(
            {
                "chart_id": "chart_sentiment_donut",
                "title": "Semantic Sentiment Distribution",
                "type": "doughnut",
                "labels": list(sent_counts.keys()),
                "datasets": [
                    {
                        "label": "Records",
                        "data": list(sent_counts.values()),
                        "backgroundColor": ["#22c55e", "#94a3b8", "#ef4444"],
                    }
                ],
            }
        )

        # Export standalone interactive Chart.js dashboard HTML
        chart_html_path = output_dir / "charts_dashboard.html"
        charts_json = script_json(charts)
        html_doc = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<meta charset="utf-8">
<title>Chart Power BI Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
  body {{ background: #090b10; color: #f1f5f9; font-family: Inter, system-ui, sans-serif; margin: 0; padding: 2rem; }}
  h1 {{ font-size: 1.5rem; margin-bottom: 0.25rem; }}
  .sub {{ color: #94a3b8; font-size: 0.9rem; margin-bottom: 1.5rem; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(440px, 1fr)); gap: 1.25rem; }}
  .card {{ background: #0f131a; border: 1px solid #222a38; border-radius: 12px; padding: 1.25rem; }}
  .card h3 {{ font-size: 0.95rem; color: #e2e8f0; margin: 0 0 1rem 0; }}
  canvas {{ max-height: 300px; }}
</style>
</head>
<body>
  <h1>Chart Power — Interactive Visual Analytics</h1>
  <div class="sub">Generated from {buffer_summary.unique_items_count} unique records across {len(buffer_summary.domains_distribution)} domain(s)</div>
  <div class="grid" id="chartGrid"></div>
  <script>
    const specs = {charts_json};
    const grid = document.getElementById('chartGrid');
    specs.forEach((sp, i) => {{
      const card = document.createElement('div');
      card.className = 'card';
      const heading = document.createElement('h3');
      heading.textContent = sp.title;
      const canvas = document.createElement('canvas');
      canvas.id = `c_${{i}}`;
      card.append(heading, canvas);
      grid.appendChild(card);
      new Chart(document.getElementById(`c_${{i}}`), {{
        type: sp.type,
        data: {{ labels: sp.labels, datasets: sp.datasets }},
        options: {{
          responsive: true,
          plugins: {{ legend: {{ labels: {{ color: '#cbd5e1' }} }} }},
          scales: sp.type === 'doughnut' ? {{}} : {{
            x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#1e293b' }} }},
            y: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#1e293b' }} }}
          }}
        }}
      }});
    }});
  </script>
</body>
</html>"""
        chart_html_path.write_text(html_doc, encoding="utf-8")

        md_lines = [
            f"Generated **{len(charts)} interactive BI charts** covering keyword frequency, quantitative distributions, item-by-item series, and sentiment breakdown.",
            "",
            "| # | Chart Title | Chart Type | Data Series Count |",
            "| :--- | :--- | :--- | :--- |",
        ]
        for idx, c in enumerate(charts, start=1):
            md_lines.append(f"| {idx} | **{c['title']}** | `{c['type']}` | {len(c['labels'])} data points |")

        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Generated {len(charts)} interactive Chart.js visualizations and exported charts_dashboard.html.",
            markdown_content="\n".join(md_lines),
            structured_data={"charts_count": len(charts)},
            chart_specs=charts,
            artifact_files={"charts_dashboard_html": str(chart_html_path)},
            evidence=ev,
        )

    def _skill_forecast_prediction(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        metric = getattr(self, "_scenario_metric", None)
        stats = buffer_summary.numeric_stats.get(metric) if metric else None
        identifier = metric and (metric.lower() in {"id", "index", "item_index", "page_index"} or metric.lower().endswith("_id"))
        scenarios: List[Dict[str, Any]] = []
        warnings = []
        if stats and not identifier and stats.count >= 2:
            scenarios = [
                {"scenario": label, "metric": metric, "value": value, "basis": basis}
                for label, value, basis in (
                    ("Lower observed quartile", stats.p25, "P25"),
                    ("Observed midpoint", stats.median, "Median"),
                    ("Upper observed quartile", stats.p75, "P75"),
                )
            ]
            md = ("### Descriptive scenario bounds\n\n"
                  "These are observed distribution summaries, not predictions. No future horizon, growth rate or probability is estimated.\n\n"
                  "| Scenario | Metric | Value | Basis |\n| :--- | :--- | :--- | :--- |\n"
                  + "\n".join(f"| {x['scenario']} | `{metric}` | {x['value']} | {x['basis']} |" for x in scenarios))
            summary = f"Descriptive quartile bounds for '{metric}'; no predictive model fitted."
        else:
            reason = "Choose scenario_metric explicitly: a non-identifier numeric field with at least two observations."
            warnings.append(reason)
            md = "### Scenario analysis unavailable\n\n" + reason + " No probabilities or future values have been inferred."
            summary = "Scenario analysis requires an explicit eligible metric."
        return SkillOutputResult(
            skill_id=spec.skill_id, skill_name=spec.name, category=spec.category,
            summary=summary, markdown_content=md, evidence=ev, warnings=warnings,
            structured_data={"method": "descriptive_quartiles", "predictive": False, "scenarios": scenarios},
        )

    def _skill_data_bug_doctor(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        output_dir: Path,
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        issues: List[Dict[str, Any]] = []
        repaired_items: List[Dict[str, Any]] = []
        fields = sorted({k for row in items for k in row if k not in ("_meta", "_analysis")
                         and not (k.endswith("_num") and k[:-4] in buffer_summary.field_coverage)})
        repaired_count = 0
        for item in items:
            row = deepcopy(item)
            repairs = []
            meta = row["_meta"]
            for key in fields:
                value = row.get(key)
                if value is None or value == "":
                    stat = buffer_summary.numeric_stats.get(key)
                    # Only impute native numeric fields; never turn text or identifiers into numbers.
                    numeric = stat is not None and not key.lower().endswith("id") and all(
                        isinstance(other.get(key), (int, float)) and not isinstance(other.get(key), bool)
                        for other in items if other.get(key) is not None and other.get(key) != ""
                    )
                    action = "Imputed median; estimated value, not an observed fact" if numeric else "Flagged for source review; no value invented"
                    issue = {"item_index": meta["item_index"], "field": key,
                             "issue_type": "missing_field" if key not in item else "missing_value",
                             "repair_action": action, "source_url": meta["source_url"]}
                    issues.append(issue)
                    if numeric:
                        row[key] = stat.median
                        repairs.append({"field": key, "original_present": key in item,
                                        "original_value": item.get(key), "imputed_value": stat.median,
                                        "method": "dataset_median", "observed": False})
            for name, stat in buffer_summary.numeric_stats.items():
                value = item.get(name)
                iqr = stat.p75 - stat.p25
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    low, high = stat.p25 - 2.5 * iqr, stat.p75 + 2.5 * iqr
                    if value < low or value > high:
                        issues.append({"item_index": meta["item_index"], "field": name,
                                       "issue_type": "outlier", "repair_action": "Flagged for source review; original value retained",
                                       "source_url": meta["source_url"]})
            if repairs:
                repaired_count += 1
                meta.setdefault("repairs", []).extend(repairs)
                meta.setdefault("original_content_hash", meta.get("content_hash"))
                from analyst_agent.buffer.refinery import RefineryBufferAgent
                meta["content_hash"] = RefineryBufferAgent._compute_content_hash(row)
            repaired_items.append(row)
        repaired_path = output_dir / "repaired_data.json"
        repaired_path.write_text(json.dumps({"repaired_count": repaired_count, "issues_detected": len(issues),
                                              "issues": issues, "items": repaired_items}, indent=2, ensure_ascii=False), encoding="utf-8")
        md = [f"Audited {len(items)} records; detected {len(issues)} issues; imputed {repaired_count} record(s).",
              "Imputed values are estimates, recorded in `_meta.repairs`. Outliers require source review.", "",
              "| Item | Field | Issue | Action |", "| :--- | :--- | :--- | :--- |"]
        md.extend(f"| {x['item_index']} | `{x['field']}` | {x['issue_type']} | {x['repair_action']} |" for x in issues[:25])
        return SkillOutputResult(
            skill_id=spec.skill_id, skill_name=spec.name, category=spec.category,
            summary=f"Detected {len(issues)} data-quality issues; imputed {repaired_count} record(s).",
            markdown_content="\n".join(md), structured_data={"issues_count": len(issues), "issues": issues, "repaired_count": repaired_count},
            artifact_files={"repaired_data_json": str(repaired_path)}, evidence=ev,
        )

    def _skill_ui_ux_designer(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        output_dir: Path,
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        fields = [k for k in buffer_summary.field_coverage.keys() if not k.endswith("_num")]
        proto_path = output_dir / "ui_prototype.html"
        sample_json = script_json(items[:24])

        html_proto = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
<meta charset="utf-8">
<title>UI Prototype — Data Explorer</title>
<script src="https://cdn.tailwindcss.com"></script>
</head>
<body class="bg-[#090b10] text-slate-100 min-h-screen p-6 font-sans">
  <div class="max-w-6xl mx-auto space-y-6">
    <header class="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
      <div>
        <span class="text-xs uppercase tracking-wider text-sky-400 font-semibold">Auto-Generated UI/UX Prototype</span>
        <h1 class="text-xl font-bold mt-0.5">Interactive Data Explorer ({len(items)} Records)</h1>
      </div>
      <div class="flex items-center gap-3">
        <input id="q" type="search" placeholder="Filter records..." class="bg-[#0f131a] border border-slate-700 rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:border-sky-400">
      </div>
    </header>
    <div id="cards" class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4"></div>
  </div>
  <script>
    const items = {sample_json};
    const escapeText = value => String(value ?? '').replace(/[&<>"']/g, c => ({{'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}}[c]));
    function safeLink(value) {{
      try {{ const u = new URL(String(value)); return ['http:', 'https:', 'file:'].includes(u.protocol) ? u.href : '#'; }}
      catch {{ return '#'; }}
    }}
    const container = document.getElementById('cards');
    const qInput = document.getElementById('q');
    function render(filter = '') {{
      const term = filter.toLowerCase();
      container.innerHTML = '';
      items.filter(it => JSON.stringify(it).toLowerCase().includes(term)).forEach(it => {{
        const meta = it._meta || {{}};
        const analysis = it._analysis || {{}};
        const title = it.name || it.title || `Record #${{escapeText(meta.item_index)}}`;
        const fieldsHtml = Object.entries(it)
          .filter(([k]) => !['_meta', '_analysis', 'name', 'title', 'markdown'].includes(k) && !k.endsWith('_num'))
          .slice(0, 5)
          .map(([k, v]) => `<div class="text-xs text-slate-400"><span class="text-slate-500">${{escapeText(k)}}:</span> <span class="text-slate-200">${{escapeText(String(v ?? '-').slice(0, 110))}}</span></div>`)
          .join('');
        const card = document.createElement('div');
        card.className = 'bg-[#0f131a] border border-slate-800 hover:border-sky-500/50 rounded-xl p-4 flex flex-col justify-between gap-3 transition';
        card.innerHTML = `
          <div class="space-y-2">
            <div class="flex items-center justify-between gap-2">
              <span class="text-[11px] px-2 py-0.5 rounded bg-sky-500/10 text-sky-300 border border-sky-500/20">${{escapeText(analysis.category || meta.domain || 'record')}}</span>
              <span class="text-[11px] text-slate-500">#${{escapeText(meta.item_index)}}</span>
            </div>
            <h3 class="font-semibold text-slate-100 text-sm">${{escapeText(title)}}</h3>
            <div class="space-y-1">${{fieldsHtml}}</div>
          </div>
          <div class="pt-2 border-t border-slate-800/80 flex items-center justify-between text-xs">
            <span class="text-slate-500">${{escapeText(meta.domain || '')}}</span>
            <a href="${{escapeText(safeLink(meta.source_url))}}" target="_blank" class="text-sky-400 hover:underline">Open Source ↗</a>
          </div>`;
        container.appendChild(card);
      }});
    }}
    qInput.addEventListener('input', e => render(e.target.value));
    render();
  </script>
</body>
</html>"""
        proto_path.write_text(html_proto, encoding="utf-8")

        md_lines = [
            "### Data-Driven UI/UX Architecture & Component Spec",
            f"- **Detected Schema Fields ({len(fields)}):** `{', '.join(fields)}`",
            "- **Recommended Layout Pattern:** Responsive 3-Column Card Grid + Instant Search Bar + Provenance Drawer",
            "- **Design Tokens:** Dark Slate Canvas (`#090b10`), Elevated Surface (`#0f131a`), Sky Accent (`#38bdf8`)",
            f"- **Interactive HTML Prototype:** Exported to `{proto_path.name}` (ready to open in browser).",
        ]
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Designed UI component architecture for {len(fields)} fields and exported runnable ui_prototype.html.",
            markdown_content="\n".join(md_lines),
            structured_data={"schema_fields": fields},
            artifact_files={"ui_prototype_html": str(proto_path)},
            evidence=ev,
        )

    def _skill_slide_deck_builder(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        gap_matrix: List[GapComparisonItem],
        action_items: List[ActionItem],
        goal: str,
        output_dir: Path,
        ref_project: Optional[ReferenceProjectContext],
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        esc = html_lib.escape
        slides: List[Dict[str, Any]] = [
            {
                "title": "Executive Intelligence Briefing",
                "subtitle": goal,
                "bullets": [
                    f"Dataset Volume: {buffer_summary.unique_items_count} unique verified records ({buffer_summary.duplicates_removed} duplicates removed)",
                    f"Source Domains: {', '.join(buffer_summary.domains_distribution.keys()) or 'N/A'}",
                    f"Reference Project: {ref_project.name if ref_project else 'Standalone Market Analysis'}",
                ],
            },
            {
                "title": "Quantitative Profile & Key Metrics",
                "subtitle": "Stage 1 Mechanical Telemetry (0-Token Ground Truth)",
                "bullets": [
                    f"{st.field_name}: Min={st.min} | Median={st.median} | Mean={st.mean} | Max={st.max} (N={st.count})"
                    for st in buffer_summary.numeric_stats.values()
                ]
                or [f"Top Keywords: {', '.join(k['keyword'] for k in buffer_summary.top_keywords[:8])}"],
            },
            {
                "title": "Key Market Trends & Patterns",
                "subtitle": "Grounded in _meta.source_url Evidence",
                "bullets": [f"[{t.category.upper()}] {t.title}: {t.description}" for t in trends[:4]],
            },
            {
                "title": "Benchmark & Gap Comparison Matrix",
                "subtitle": f"Comparison vs {ref_project.name}" if ref_project else "Market Benchmark Dimensions",
                "bullets": [
                    f"{g.dimension} ({g.gap_severity}): {g.market_or_scraped_state} -> {g.reference_project_state or ''}"
                    for g in gap_matrix[:4]
                ],
            },
            {
                "title": "Prioritized Improvement Roadmap (P0 / P1 / P2)",
                "subtitle": "Concrete Action Items with Traceable Provenance",
                "bullets": [
                    f"[{a.priority}] {a.title} ({a.target_module_or_area}): {a.proposed_action}"
                    for a in action_items[:5]
                ],
            },
        ]

        slide_html_path = output_dir / "slide_deck.html"
        slides_html_blocks = ""
        for idx, sl in enumerate(slides, start=1):
            bullets_li = "".join(f"<li>{esc(b)}</li>" for b in sl["bullets"])
            slides_html_blocks += f"""
            <section class="slide {'active' if idx == 1 else ''}">
              <div class="slide-num">Slide {idx} / {len(slides)}</div>
              <h1>{esc(sl['title'])}</h1>
              <p class="sub">{esc(sl['subtitle'])}</p>
              <ul>{bullets_li}</ul>
            </section>"""

        deck_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Presentation Slide Deck</title>
<style>
  body {{ margin: 0; background: #090b10; color: #f8fafc; font-family: Inter, system-ui, sans-serif; overflow: hidden; }}
  .deck {{ width: 100vw; height: 100vh; display: flex; align-items: center; justify-content: center; }}
  .slide {{ display: none; width: 84vw; max-width: 1080px; min-height: 62vh; background: #0f131a; border: 1px solid #222a38; border-radius: 20px; padding: 3.5rem 4rem; box-shadow: 0 20px 60px rgba(0,0,0,0.6); }}
  .slide.active {{ display: block; }}
  .slide-num {{ color: #38bdf8; font-size: 0.85rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; }}
  h1 {{ font-size: 2.3rem; margin: 0.6rem 0 0.4rem 0; color: #f1f5f9; }}
  .sub {{ font-size: 1.1rem; color: #94a3b8; margin-bottom: 2rem; border-bottom: 1px solid #1e293b; padding-bottom: 1rem; }}
  ul {{ font-size: 1.18rem; line-height: 1.75; color: #e2e8f0; padding-left: 1.4rem; }}
  li {{ margin-bottom: 0.85rem; }}
  .controls {{ position: fixed; bottom: 1.5rem; right: 2rem; display: flex; gap: 0.5rem; }}
  button {{ background: #1e293b; color: #f1f5f9; border: 1px solid #334155; padding: 0.5rem 1rem; border-radius: 8px; cursor: pointer; font-weight: 600; }}
  button:hover {{ border-color: #38bdf8; }}
</style>
</head>
<body>
  <div class="deck">{slides_html_blocks}</div>
  <div class="controls">
    <button onclick="move(-1)">← Prev</button>
    <button onclick="move(1)">Next →</button>
  </div>
  <script>
    let cur = 0;
    const slides = document.querySelectorAll('.slide');
    function move(d) {{
      slides[cur].classList.remove('active');
      cur = (cur + d + slides.length) % slides.length;
      slides[cur].classList.add('active');
    }}
    window.addEventListener('keydown', e => {{
      if (e.key === 'ArrowRight' || e.key === ' ') move(1);
      if (e.key === 'ArrowLeft') move(-1);
    }});
  </script>
</body>
</html>"""
        slide_html_path.write_text(deck_doc, encoding="utf-8")

        md_deck = "\n\n---\n\n".join(
            f"### Slide {i}: {s['title']}\n*{s['subtitle']}*\n" + "\n".join(f"- {b}" for b in s["bullets"])
            for i, s in enumerate(slides, start=1)
        )
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Built a {len(slides)}-slide executive presentation deck and exported interactive slide_deck.html.",
            markdown_content=md_deck,
            structured_data={"slides_count": len(slides), "slides": slides},
            artifact_files={"slide_deck_html": str(slide_html_path)},
            evidence=ev,
        )

    def _skill_competitor_intel(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        ref_project: Optional[ReferenceProjectContext],
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        domains = ", ".join(buffer_summary.domains_distribution.keys()) or "scraped sources"
        md = "\n".join(
            [
                "### Competitive Battlecard & SWOT Matrix",
                "",
                "| Quadrant | Strategic Assessment | Supporting Evidence |",
                "| :--- | :--- | :--- |",
                f"| **Strengths (Điểm mạnh)** | Established coverage across `{domains}` with {buffer_summary.unique_items_count} structured offerings | {trends[0].title if trends else 'Core catalog'} |",
                f"| **Weaknesses (Điểm yếu)** | Sparse or missing attributes in fields: `{', '.join(k for k, v in buffer_summary.field_coverage.items() if v < 90) or 'minimal'}` | Field coverage audit |",
                f"| **Opportunities (Cơ hội)** | Differentiation via automation, schema reliability, and targeted pricing tiers | {ref_project.name if ref_project else 'Market gap'} |",
                "| **Threats (Thách thức)** | Rapid feature parity and aggressive entry-level pricing across top players | Quantitative range analysis |",
            ]
        )
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Generated SWOT matrix and competitive battlecard across {len(buffer_summary.domains_distribution)} domain(s).",
            markdown_content=md,
            structured_data={"domains_analyzed": list(buffer_summary.domains_distribution.keys())},
            evidence=ev,
        )

    def _skill_seo_content(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        kws = buffer_summary.top_keywords[:12]
        md_lines = [
            "### High-Frequency Keyword Clusters & Content Strategy",
            "",
            "| Rank | Keyword / Topic Token | Frequency | Recommended Content Pillar |",
            "| :--- | :--- | :--- | :--- |",
        ]
        for idx, k in enumerate(kws, start=1):
            w = k["keyword"]
            c = k["count"]
            md_lines.append(f"| {idx} | **`{w}`** | {c} mentions | Deep-dive guide & comparison landing page on *{w}* |")
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Extracted {len(kws)} keyword clusters and content pillars from scraped records.",
            markdown_content="\n".join(md_lines),
            structured_data={"top_keywords": kws},
            evidence=ev,
        )

    def _skill_knowledge_graph_rag(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        mermaid_lines = ["```mermaid", "flowchart LR", '  DS["Scraped Dataset"]']
        for d_idx, (dom, cnt) in enumerate(buffer_summary.domains_distribution.items(), start=1):
            mermaid_lines.append(f'  D{d_idx}["Domain: {dom} ({cnt})"]')
            mermaid_lines.append(f"  DS --> D{d_idx}")
        for kw_idx, k in enumerate(buffer_summary.top_keywords[:5], start=1):
            kw_word = k["keyword"]
            kw_cnt = k["count"]
            mermaid_lines.append(f'  K{kw_idx}["Topic: {kw_word} ({kw_cnt})"]')
            mermaid_lines.append(f"  DS --> K{kw_idx}")
        mermaid_lines.append("```")

        qa_pairs = [
            {
                "question": "What are the primary sources and record counts in this dataset?",
                "answer": f"The dataset contains {buffer_summary.unique_items_count} unique records across {', '.join(buffer_summary.domains_distribution.keys())}.",
                "source_url": ev[0].source_url if ev else "",
            }
        ]
        if trends:
            qa_pairs.append(
                {
                    "question": f"What is the key trend regarding {trends[0].title}?",
                    "answer": trends[0].description,
                    "source_url": trends[0].evidence[0].source_url if trends[0].evidence else "",
                }
            )

        qa_md = "\n".join(
            f"- **Q:** {q['question']}\n  - **A:** {q['answer']} ([Source]({q['source_url']}))"
            for q in qa_pairs
        )
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary="Built Entity-Topic Mermaid Knowledge Graph and grounded RAG Q&A pairs.",
            markdown_content="\n".join(mermaid_lines) + "\n\n### Grounded RAG Q&A Pairs\n\n" + qa_md,
            structured_data={"qa_pairs": qa_pairs},
            evidence=ev,
        )

    def _skill_automation_alerts(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        output_dir: Path,
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        rules: List[Dict[str, Any]] = []
        for fname, st in buffer_summary.numeric_stats.items():
            rules.append(
                {
                    "rule_id": f"alert_{fname}_drop",
                    "metric": fname,
                    "condition": f"{fname} < {st.p25}",
                    "severity": "high",
                    "description": f"Trigger alert when {fname} drops below P25 threshold ({st.p25}).",
                }
            )
            rules.append(
                {
                    "rule_id": f"alert_{fname}_spike",
                    "metric": fname,
                    "condition": f"{fname} > {st.p75}",
                    "severity": "medium",
                    "description": f"Trigger alert when {fname} exceeds P75 threshold ({st.p75}).",
                }
            )
        rules.append(
            {
                "rule_id": "alert_schema_completeness",
                "metric": "field_coverage",
                "condition": "coverage < 80%",
                "severity": "critical",
                "description": "Trigger schema drift alert if core field completeness falls below 80%.",
            }
        )
        rules_path = output_dir / "alert_rules.json"
        rules_path.write_text(json.dumps({"rules": rules}, indent=2, ensure_ascii=False), encoding="utf-8")

        md_lines = [
            "### Automated Monitoring & Webhook Alert Rules",
            "",
            "| Rule ID | Metric | Trigger Condition | Severity | Action |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for r in rules:
            md_lines.append(
                f"| `{r['rule_id']}` | `{r['metric']}` | `{r['condition']}` | **{r['severity'].upper()}** | {r['description']} |"
            )
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Generated {len(rules)} automated threshold & schema-drift monitoring rules (alert_rules.json).",
            markdown_content="\n".join(md_lines),
            structured_data={"rules": rules},
            artifact_files={"alert_rules_json": str(rules_path)},
            evidence=ev,
        )

    def _skill_project_improver(
        self,
        spec: SkillSpec,
        gap_matrix: List[GapComparisonItem],
        action_items: List[ActionItem],
        ref_project: Optional[ReferenceProjectContext],
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        md_lines = [
            f"### Engineering Improvement Plan ({'Reference Project: ' + ref_project.name if ref_project else 'Standalone Architecture'})",
            "",
        ]
        for idx, a in enumerate(action_items, start=1):
            md_lines.extend(
                [
                    f"#### [{a.priority}] {idx}. {a.title}",
                    f"- **Target Module:** `{a.target_module_or_area or 'General'}`",
                    f"- **Rationale:** {a.rationale}",
                    f"- **Implementation Step:** {a.proposed_action}",
                    f"- **Expected Impact:** {a.expected_impact}",
                    "",
                ]
            )
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Produced {len( gap_matrix )} gap comparisons and {len(action_items)} prioritized engineering action items.",
            markdown_content="\n".join(md_lines),
            structured_data={
                "gaps_count": len(gap_matrix),
                "actions_count": len(action_items),
            },
            evidence=ev,
        )

    def _skill_trend_analysis(
        self,
        spec: SkillSpec,
        trends: List[TrendFinding],
        buffer_summary: DatasetBufferSummary,
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        md_lines = ["### Grounded Trend & Pattern Findings", ""]
        for idx, t in enumerate(trends, start=1):
            md_lines.extend(
                [
                    f"#### {idx}. [{t.category.upper()}] {t.title} *(Impact: {t.impact_level})*",
                    f"- {t.description}",
                    f"- **Metric Support:** `{t.metric_support or 'N/A'}`",
                    "",
                ]
            )
        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Synthesized {len(trends)} grounded trends and quantitative patterns.",
            markdown_content="\n".join(md_lines),
            structured_data={"trends_count": len(trends)},
            evidence=ev,
        )

    def _skill_executive_or_custom(
        self,
        spec: SkillSpec,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        action_items: List[ActionItem],
        goal: str,
        ev: List[EvidenceRef],
    ) -> SkillOutputResult:
        md_lines = [
            f"### {spec.name} — Synthesis",
            f"- **Objective:** {goal}",
            f"- **Skill Mission:** {spec.description}",
            f"- **Dataset Scope:** {buffer_summary.unique_items_count} unique records across {len(buffer_summary.domains_distribution)} domain(s).",
            "",
            "#### Key Highlights",
        ]
        for t in trends[:3]:
            md_lines.append(f"- **{t.title}:** {t.description}")
        for a in action_items[:3]:
            md_lines.append(f"- **[{a.priority}] {a.title}:** {a.proposed_action}")

        return SkillOutputResult(
            skill_id=spec.skill_id,
            skill_name=spec.name,
            category=spec.category,
            summary=f"Completed '{spec.name}' across {buffer_summary.unique_items_count} records.",
            markdown_content="\n".join(md_lines),
            structured_data={"records_analyzed": buffer_summary.unique_items_count},
            evidence=ev,
        )
