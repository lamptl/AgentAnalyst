from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from analyst_agent.config.models import (
    AnalysisGoalType,
    AnalysisRequest,
    DatasetBufferSummary,
    ReferenceProjectContext,
    SpecialistPlan,
)
from analyst_agent.specialists.llm_client import AnalystLLMClient, fallback_reason
from analyst_agent.skills_engine.telemetry import crash_profile


class ChiefAnalystCoordinator:
    """
    STAGE 2 (Chief of Staff / Coordinator Agent):
    - Synthesizes a 'Forest View' of the dataset buffer + user goal + optional Reference Project.
    - Clusters root themes and decides which specialist sub-agents to dispatch and which `_meta.source_url`s
      deserve priority focus.
    - Supports both LLM-powered planning and 0-token deterministic planning.
    """

    def __init__(self, llm_client: Optional[AnalystLLMClient] = None) -> None:
        self._llm = llm_client
        self.warnings: List[str] = []

    async def build_plan(
        self,
        request: AnalysisRequest,
        buffer_summary: DatasetBufferSummary,
        items: List[Dict[str, Any]],
        ref_project: Optional[ReferenceProjectContext] = None,
        use_llm: bool = True,
    ) -> Tuple[SpecialistPlan, int, float]:
        det_plan = self._build_deterministic_plan(request, buffer_summary, items, ref_project)
        if not use_llm or self._llm is None or not items:
            return det_plan, 0, 0.0

        sample_preview = [
            {
                "item_index": it.get("_meta", {}).get("item_index"),
                "source_url": it.get("_meta", {}).get("source_url"),
                **{k: v for k, v in it.items() if k != "_meta" and not (isinstance(v, str) and len(v) > 300)},
            }
            for it in items[:15]
        ]

        sys_prompt = (
            "You are the Chief of Staff Coordinator Agent (Stage 2). "
            "Take a high-level 'Forest View' of the dataset summary, user goal, and optional Reference Project. "
            "Identify root themes, select priority source URLs, and issue instructions to the 3 Specialist Sub-Agents "
            "(trend_agent, deep_dive_agent, improvement_agent). Output valid JSON only."
        )
        user_prompt = (
            f"User Analysis Goal: {request.goal} (goal_type={request.goal_type.value})\n"
            f"Has Reference Project: {ref_project is not None}\n"
            f"Reference Project Summary: {ref_project.model_dump(exclude={'raw_excerpts'}) if ref_project else 'None'}\n\n"
            f"Stage 1 Dataset Buffer Summary:\n"
            f"{json.dumps(buffer_summary.model_dump(exclude={'url_index'}), ensure_ascii=False, indent=2)}\n\n"
            f"Sample Items Preview:\n{json.dumps(sample_preview, ensure_ascii=False, indent=2)}\n\n"
            "Return JSON matching:\n"
            "{\n"
            '  "forest_view_summary": "...",\n'
            '  "root_themes": ["theme1", "theme2"],\n'
            '  "deep_dive_candidate_urls": ["url1", "url2"],\n'
            '  "specialist_instructions": {\n'
            '    "trend_agent": "...",\n'
            '    "deep_dive_agent": "...",\n'
            '    "improvement_agent": "..."\n'
            "  }\n"
            "}"
        )

        try:
            res = await self._llm.complete_json(sys_prompt, user_prompt)
            data = res.data
            plan = SpecialistPlan(
                forest_view_summary=str(data.get("forest_view_summary") or det_plan.forest_view_summary),
                root_themes=list(data.get("root_themes") or det_plan.root_themes),
                has_reference_project=ref_project is not None,
                run_trend_agent=det_plan.run_trend_agent,
                run_enrichment_agent=request.enable_batch_enrichment,
                run_improvement_agent=det_plan.run_improvement_agent,
                deep_dive_candidate_urls=list(data.get("deep_dive_candidate_urls") or det_plan.deep_dive_candidate_urls)[:10],
                specialist_instructions={
                    **det_plan.specialist_instructions,
                    **(data.get("specialist_instructions") or {}),
                },
            )
            return plan, res.prompt_tokens + res.completion_tokens, res.cost_usd
        except Exception as exc:
            self.warnings.append(f"Coordinator used deterministic fallback ({fallback_reason(exc)}).")
            return det_plan, 0, 0.0

    @staticmethod
    def _build_deterministic_plan(
        request: AnalysisRequest,
        buffer_summary: DatasetBufferSummary,
        items: List[Dict[str, Any]],
        ref_project: Optional[ReferenceProjectContext],
    ) -> SpecialistPlan:
        top_kw = [str(k["keyword"]) for k in buffer_summary.top_keywords[:6]]
        domains = ", ".join(f"{d} ({c})" for d, c in buffer_summary.domains_distribution.items())
        num_fields = ", ".join(buffer_summary.numeric_stats.keys()) or "none"

        ref_note = (
            f"Comparing scraped data against Reference Project '{ref_project.name}' "
            f"(stack: {', '.join(ref_project.tech_stack) or 'general'}, features: {len(ref_project.key_features)})."
            if ref_project
            else "Standalone mode (no Reference Project provided): deriving intrinsic market trends, benchmarks, and improvement opportunities."
        )

        forest_summary = (
            f"Dataset contains {buffer_summary.unique_items_count} unique records "
            f"({buffer_summary.duplicates_removed} duplicates removed) across domains [{domains}]. "
            f"Quantitative metrics tracked: [{num_fields}]. {ref_note}"
        )

        candidate_urls: List[str] = []
        for it in items[:10]:
            u = it.get("_meta", {}).get("source_url")
            if u and u not in candidate_urls:
                candidate_urls.append(u)

        profile = crash_profile(items)
        plan = SpecialistPlan(
            forest_view_summary=forest_summary,
            root_themes=top_kw or ["general_dataset_analysis"],
            has_reference_project=ref_project is not None,
            run_trend_agent=True,
            run_enrichment_agent=request.enable_batch_enrichment,
            run_improvement_agent=True,
            deep_dive_candidate_urls=candidate_urls[:5],
            specialist_instructions={
                "trend_agent": (
                    f"Identify dominant patterns, price/metric distributions, and anomalies aligned with goal: '{request.goal}'. "
                    "Every finding MUST cite valid (item_index, source_url) from _meta."
                ),
                "deep_dive_agent": (
                    "Enrich records with normalized category, sentiment, and key tags; flag or deep-scrape sparse items."
                ),
                "improvement_agent": (
                    f"Perform direct gap comparison against Reference Project '{ref_project.name}' and propose prioritized P0/P1/P2 improvements."
                    if ref_project
                    else "Synthesize market best practices, unmet needs, and actionable strategic improvements from the dataset."
                ),
            },
        )
        if profile:
            plan.root_themes = sorted({str(row.get("category") or row.get("issue_type") or "crash") for row in items})[:8]
            plan.forest_view_summary = profile.summary()
            plan.specialist_instructions.update({
                "trend_agent": "Rank observed crash impact across all platforms; overlapping window totals are not a time series.",
                "deep_dive_agent": "Preserve error category, file, method, and input-reported patch status. Sentiment is not applicable.",
                "improvement_agent": "Separate reported patches, unfixed issues, and historical issues. Inspect matched code, state hypotheses and required tests; never assert release inclusion without build evidence.",
            })
        return plan
