from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from analyst_agent.config.models import (
    ActionItem, DatasetBufferSummary, EvidenceRef, GapComparisonItem,
    ReferenceProjectContext, SkillOutputResult, TrendFinding, VerificationResult,
)
from analyst_agent.skills_engine.telemetry import crash_profile, number


class GroundingVerifierAgent:
    """Mechanical integrity checks. A valid reference is not proof of a claim's meaning."""

    @staticmethod
    def metric_issues(trend: TrendFinding, summary: DatasetBufferSummary, items: Optional[List[Dict[str, Any]]] = None) -> List[str]:
        if not trend.metric_support:
            return []
        if trend.metric_scope == "evidence":
            if not trend.metric_field or items is None:
                return [f"Trend '{trend.title}': evidence-scoped metrics require a field and source records."]
            indices = {ref.item_index for ref in trend.evidence}
            values = [number(row.get(trend.metric_field)) for row in items if row["_meta"]["item_index"] in indices]
            values = [value for value in values if value is not None]
            claims = re.findall(r"\b(sum|count)\s*=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)", trend.metric_support)
            keys = re.findall(r"\b([A-Za-z_]\w*)\s*=", trend.metric_support)
            expected = {"sum": sum(values), "count": len(values)}
            if not claims or len(claims) != len(keys) or any(
                not math.isclose(expected[key], float(value), rel_tol=1e-9, abs_tol=0.005) for key, value in claims
            ):
                return [f"Trend '{trend.title}': evidence-scoped counts do not match the cited records."]
            return []
        allowed_keys = {"count", "n", "min", "max", "mean", "median", "p25", "p75", "domains", "unique_items"}
        declared_keys = re.findall(r"\b([A-Za-z_]\w*)\s*=", trend.metric_support)
        if any(key.lower() not in allowed_keys for key in declared_keys):
            return [f"Trend '{trend.title}': unsupported statistic in metric_support."]
        matches = re.findall(
            r"\b(count|n|min|max|mean|median|p25|p75|domains|unique_items)\s*=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)",
            trend.metric_support, re.IGNORECASE,
        )
        if not matches or len(matches) != len(declared_keys):
            return [f"Trend '{trend.title}': metric_support must declare checkable key=value statistics."]
        claims = [("count" if key.lower() == "n" else key.lower(), float(value)) for key, value in matches]
        remaining = []
        for key, value in claims:
            expected = {"domains": len(summary.domains_distribution), "unique_items": summary.unique_items_count}.get(key)
            if expected is None:
                remaining.append((key, value))
            elif value != expected:
                return [f"Trend '{trend.title}': {key}={value} disagrees with dataset ({expected})."]
        if remaining and not trend.metric_field:
            return [f"Trend '{trend.title}': metric_field is required for numeric statistics."]
        candidates = list(summary.numeric_stats.values())
        if trend.metric_field:
            candidates = [s for s in candidates if s.field_name == trend.metric_field]
        if remaining and not any(all(math.isclose(float(getattr(s, key)), value, rel_tol=1e-9, abs_tol=0.005) for key, value in remaining) for s in candidates):
            return [f"Trend '{trend.title}': declared statistics do not match one dataset metric."]
        return []

    @staticmethod
    def verify(
        items: List[Dict[str, Any]],
        buffer_summary: DatasetBufferSummary,
        trends: List[TrendFinding],
        gap_matrix: List[GapComparisonItem],
        action_items: List[ActionItem],
        ref_project: Optional[ReferenceProjectContext] = None,
        skill_results: Optional[Dict[str, SkillOutputResult]] = None,
        unchecked_sections: Optional[List[str]] = None,
    ) -> VerificationResult:
        lookup = {int(it["_meta"]["item_index"]): it for it in items}
        total, valid = 0, 0
        invalid: List[str] = []
        ungrounded: List[str] = []
        missing: List[str] = []
        metrics: List[str] = []
        unchecked = list(unchecked_sections or [])
        profile = crash_profile(items)

        def normalize(value: str) -> str:
            return " ".join(value.split()).casefold()

        def strings(value: Any) -> List[str]:
            if isinstance(value, dict):
                return [s for k, v in value.items() if k not in ("_meta", "_analysis") for s in strings(v)]
            if isinstance(value, list):
                return [s for v in value for s in strings(v)]
            return [str(value)] if value is not None else []

        def check(label: str, refs: List[EvidenceRef]) -> None:
            nonlocal total, valid
            if not refs:
                ungrounded.append(f"{label} has no evidence citation.")
            for ev in refs:
                total += 1
                target = lookup.get(ev.item_index)
                if target is None or ev.source_url != target["_meta"].get("source_url"):
                    invalid.append(f"{label}: invalid (item_index={ev.item_index}, source_url={ev.source_url!r}) pair.")
                    continue
                if ev.content_hash is not None and ev.content_hash != target["_meta"].get("content_hash"):
                    invalid.append(f"{label}: content_hash does not match item {ev.item_index}.")
                    continue
                if ev.snippet and not any(normalize(ev.snippet) in normalize(s) for s in strings(target)):
                    invalid.append(f"{label}: supporting excerpt was not found in item {ev.item_index}.")
                    continue
                valid += 1

        if not items:
            missing.append("No usable data records.")
        if not trends:
            missing.append("No trend findings were generated.")
        if not action_items:
            missing.append("No actionable improvement items were generated.")
        for index, trend in enumerate(trends, 1):
            check(f"Trend #{index}", trend.evidence)
            metrics.extend(GroundingVerifierAgent.metric_issues(trend, buffer_summary, items))
        for index, gap in enumerate(gap_matrix, 1):
            check(f"Gap #{index}", gap.evidence)
        for index, action in enumerate(action_items, 1):
            check(f"Action #{index}", action.evidence)
            if profile and action.priority == "P0" and not any(
                lookup.get(ref.item_index, {}).get("severity") == "P0" for ref in action.evidence
            ):
                ungrounded.append(f"Action #{index}: P0 priority has no matching input severity evidence.")
            available_code = ref_project.source_code_excerpts if ref_project else {}
            if any(path not in available_code for path in action.code_references):
                invalid.append(f"Action #{index}: code reference does not match a loaded source excerpt.")
            if action.verification_status == "code_context_available" and not action.code_references:
                missing.append(f"Action #{index}: code context was claimed without a source reference.")
            if ref_project and not action.target_module_or_area:
                missing.append(f"Action #{index} is missing target_module_or_area.")
        for sid, skill in (skill_results or {}).items():
            check(f"Skill '{sid}'", skill.evidence)
            invalid.extend(f"Skill '{sid}': {error}" for error in skill.verification_errors)
            # Check inline references everywhere in the final skill output, not just its evidence field.
            content = json.dumps({"summary": skill.summary, "markdown": skill.markdown_content, "data": skill.structured_data}, ensure_ascii=False)
            for index, url in re.findall(r"\[Item #([0-9]+)\]\(([^)]+)\)", content):
                check(f"Skill '{sid}' inline reference", [EvidenceRef(item_index=int(index), source_url=url)])
            if skill.narrative_origin == "llm":
                unchecked.append(f"Skill '{sid}': LLM narrative meaning and recommendations.")
        issues = invalid + ungrounded + missing + metrics
        score = max(0.0, 100.0 - 15 * len(invalid) - 20 * len(ungrounded) - 10 * len(missing) - 20 * len(metrics))
        return VerificationResult(
            passed=not issues, score=score, total_citations_checked=total,
            valid_citations_count=valid, invalid_citations=invalid,
            ungrounded_claims=ungrounded, missing_dimensions=missing, metric_errors=metrics,
            unchecked_sections=list(dict.fromkeys(unchecked)),
            healing_instructions=("Correct or withdraw unsupported claims. Preserve exact evidence; do not substitute unrelated records.\n" + "\n".join(issues)) if issues else None,
        )

    @staticmethod
    def deterministic_self_heal(
        items: List[Dict[str, Any]], trends: List[TrendFinding],
        gap_matrix: List[GapComparisonItem], action_items: List[ActionItem],
        ref_project: Optional[ReferenceProjectContext] = None,
    ) -> Tuple[List[TrendFinding], List[GapComparisonItem], List[ActionItem]]:
        """Compatibility API: leave evidence intact. Only regeneration can repair a claim."""
        return trends, gap_matrix, action_items
