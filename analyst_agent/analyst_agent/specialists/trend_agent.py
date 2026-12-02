from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from analyst_agent.config.models import (
    DatasetBufferSummary,
    EvidenceRef,
    SpecialistPlan,
    TrendFinding,
)
from analyst_agent.specialists.llm_client import AnalystLLMClient, fallback_reason
from analyst_agent.skills_engine.telemetry import crash_profile


class TrendPatternAgent:
    """
    STAGE 3A (Trend & Pattern Specialist Sub-Agent):
    - Analyzes Stage 1 quantitative stats + item records to surface key trends, patterns, pain points, and outliers.
    - Enforces strict citation grounding (`EvidenceRef` with `item_index`, `source_url`, `content_hash`).
    - Includes a 0-token deterministic statistical trend analyzer when running without LLM API keys.
    """

    def __init__(self, llm_client: Optional[AnalystLLMClient] = None) -> None:
        self._llm = llm_client
        self.warnings: List[str] = []

    async def analyze(
        self,
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        plan: SpecialistPlan,
        goal: str,
        use_llm: bool = True,
        healing_feedback: Optional[str] = None,
    ) -> Tuple[List[TrendFinding], int, float]:
        det_trends = self.build_deterministic_trends(items, buffer_summary)
        if not use_llm or self._llm is None or not items:
            return det_trends, 0, 0.0

        compact_items = [
            {
                "item_index": it["_meta"]["item_index"],
                "source_url": it["_meta"]["source_url"],
                "content_hash": it["_meta"].get("content_hash"),
                **{
                    k: (v[:240] if isinstance(v, str) else v)
                    for k, v in it.items()
                    if k != "_meta"
                },
            }
            for it in items[:40]
        ]

        healing_clause = (
            f"\nCRITICAL SELF-HEALING FIX REQUIRED FROM VERIFIER:\n{healing_feedback}\n"
            if healing_feedback
            else ""
        )

        sys_prompt = (
            "You are the Stage 3A Trend & Pattern Specialist Agent operating inside a constrained verification framework. "
            "Every single finding MUST cite real `item_index` and `source_url` values from the provided items list, "
            "and any numerical claim MUST match the Stage 1 Mechanical Stats. Output valid JSON only."
            " Crash telemetry requires platform, impact, and patch-status analysis. Cross-sectional distributions and overlapping windows are not a temporal trend."
        )
        user_prompt = (
            f"Analysis Goal: {goal}\n"
            f"Coordinator Instruction: {plan.specialist_instructions.get('trend_agent', '')}\n"
            f"{healing_clause}\n"
            f"Stage 1 Mechanical Stats:\n"
            f"{json.dumps(buffer_summary.model_dump(exclude={'url_index'}), ensure_ascii=False, indent=2)}\n\n"
            f"Grounded Items (with mandatory item_index & source_url):\n"
            f"{json.dumps(compact_items, ensure_ascii=False, indent=2)}\n\n"
            "Return JSON with key `trends` (array of 3 to 6 objects):\n"
            "{\n"
            '  "trends": [\n'
            "    {\n"
            '      "title": "...",\n'
            '      "category": "trend|pattern|anomaly|pain_point|hotspot",\n'
            '      "description": "...",\n'
            '      "impact_level": "high|medium|low",\n'
            '      "metric_field": "Exact numeric field name from Stage 1, or null for dataset-level counts",\n'
            '      "metric_support": "Exact stat from Stage 1 (e.g. mean=25.0, min=10.0, max=50.0 across N=6 items)",\n'
            '      "evidence": [\n'
            '        {"item_index": 1, "source_url": "https://...", "snippet": "..."}\n'
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}"
        )

        try:
            res = await self._llm.complete_json(sys_prompt, user_prompt)
            raw_trends = res.data.get("trends") or []
            parsed_trends: List[TrendFinding] = []

            for t in raw_trends:
                if not isinstance(t, dict):
                    continue
                ev_list = [EvidenceRef.model_validate(ev) for ev in (t.get("evidence") or [])]
                cat = t.get("category") if t.get("category") in ("trend", "pattern", "anomaly", "pain_point", "hotspot") else "trend"
                imp = t.get("impact_level") if t.get("impact_level") in ("high", "medium", "low") else "medium"
                parsed_trends.append(
                    TrendFinding(
                        title=str(t.get("title") or "Identified Pattern"),
                        category=cat,  # type: ignore[arg-type]
                        description=str(t.get("description") or ""),
                        impact_level=imp,  # type: ignore[arg-type]
                        metric_support=str(t.get("metric_support") or "") or None,
                        metric_field=t.get("metric_field"),
                        evidence=ev_list,
                    )
                )

            if not parsed_trends:
                self.warnings.append("Trend specialist returned no findings; deterministic fallback used.")
            if crash_profile(items) and parsed_trends:
                for finding in parsed_trends:
                    finding.description = "LLM interpretation (not independently verified): " + finding.description
                return det_trends + parsed_trends, res.prompt_tokens + res.completion_tokens, res.cost_usd
            return (parsed_trends or det_trends), res.prompt_tokens + res.completion_tokens, res.cost_usd
        except Exception as exc:
            self.warnings.append(f"Trend specialist used deterministic fallback ({fallback_reason(exc)}).")
            return det_trends, 0, 0.0

    @staticmethod
    def build_deterministic_trends(
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
    ) -> List[TrendFinding]:
        """0-token deterministic trend & outlier detection grounded in `_meta.source_url`."""
        findings: List[TrendFinding] = []
        if not items:
            return findings
        profile = crash_profile(items)
        if profile:
            return profile.trends()

        # 1. Quantitative distribution & outlier finding for each numeric metric
        for field_name, stat in buffer_summary.numeric_stats.items():
            min_item = min(
                (it for it in items if isinstance(it.get(field_name), (int, float))),
                key=lambda x: float(x[field_name]),
                default=items[0],
            )
            max_item = max(
                (it for it in items if isinstance(it.get(field_name), (int, float))),
                key=lambda x: float(x[field_name]),
                default=items[-1],
            )
            ev_refs = [
                EvidenceRef(
                    item_index=min_item["_meta"]["item_index"],
                    source_url=min_item["_meta"]["source_url"],
                    content_hash=min_item["_meta"].get("content_hash"),
                    snippet=str(min_item.get(field_name)),
                )
            ]
            if max_item["_meta"]["item_index"] != min_item["_meta"]["item_index"]:
                ev_refs.append(
                    EvidenceRef(
                        item_index=max_item["_meta"]["item_index"],
                        source_url=max_item["_meta"]["source_url"],
                        content_hash=max_item["_meta"].get("content_hash"),
                        snippet=str(max_item.get(field_name)),
                    )
                )

            findings.append(
                TrendFinding(
                    title=f"Quantitative Distribution & Range of '{field_name}'",
                    category="pattern",
                    description=(
                        f"Across {stat.count} records with '{field_name}', values range from {stat.min} to {stat.max} "
                        f"with a mean of {stat.mean} and median of {stat.median} (IQR: {stat.p25} - {stat.p75})."
                    ),
                    impact_level="medium",
                    metric_support=f"count={stat.count}, min={stat.min}, max={stat.max}, mean={stat.mean}, median={stat.median}",
                    evidence=ev_refs,
                    metric_field=field_name,
                )
            )

        # 2. Dominant keyword / topic cluster
        if buffer_summary.top_keywords:
            top_5 = ", ".join(f"'{k['keyword']}' ({k['count']})" for k in buffer_summary.top_keywords[:5])
            sample_ev = [
                EvidenceRef(
                    item_index=it["_meta"]["item_index"],
                    source_url=it["_meta"]["source_url"],
                    content_hash=it["_meta"].get("content_hash"),
                    snippet=str(it.get("title") or it.get("name") or "")[:120] or None,
                )
                for it in items[: min(3, len(items))]
            ]
            findings.append(
                TrendFinding(
                    title="Dominant Content & Topic Signals",
                    category="pattern",
                    description=f"Most frequent terms across extracted records are {top_5}.",
                    impact_level="medium",
                    metric_support=f"unique_items={buffer_summary.unique_items_count}",
                    evidence=sample_ev,
                )
            )

        # 3. Source coverage & data completeness pattern
        sparse_fields = [k for k, cov in buffer_summary.field_coverage.items() if cov < 80.0 and not k.endswith("_num")]
        first_meta = items[0]["_meta"]
        findings.append(
            TrendFinding(
                title="Source Domain & Field Completeness Audit",
                category="anomaly" if sparse_fields else "hotspot",
                description=(
                    f"Fields with partial coverage (<80%): {', '.join(sparse_fields)}."
                    if sparse_fields
                    else f"All core fields achieved >=80% completeness across {len(buffer_summary.domains_distribution)} source domain(s)."
                ),
                impact_level="medium" if sparse_fields else "low",
                metric_support=f"domains={len(buffer_summary.domains_distribution)}, unique_items={buffer_summary.unique_items_count}",
                evidence=[
                    EvidenceRef(
                        item_index=first_meta["item_index"],
                        source_url=first_meta["source_url"],
                        content_hash=first_meta.get("content_hash"),
                    )
                ],
            )
        )

        return findings
