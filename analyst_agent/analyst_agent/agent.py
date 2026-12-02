from __future__ import annotations

import uuid
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional

from analyst_agent.buffer.refinery import RefineryBufferAgent
from analyst_agent.config.models import (
    ActionItem,
    AnalysisMode,
    AnalysisReport,
    AnalysisRequest,
    AnalystJobEvent,
    GapComparisonItem,
    TrendFinding,
)
from analyst_agent.config.settings import AnalystSettings, get_analyst_settings
from analyst_agent.coordinator.chief import ChiefAnalystCoordinator
from analyst_agent.coordinator.ref_loader import ReferenceProjectLoader
from analyst_agent.reporter.publisher import ReportPublisher
from analyst_agent.skills_engine.executor import MultiSkillExecutor
from analyst_agent.skills_engine.registry import SkillRegistry
from analyst_agent.skills_engine.telemetry import crash_profile
from analyst_agent.specialists.deep_dive_agent import DeepDiveEnrichmentAgent, RescrapeCallback
from analyst_agent.specialists.improvement_agent import GapImprovementAgent
from analyst_agent.specialists.llm_client import AnalystLLMClient, ObservedLLMClient
from analyst_agent.specialists.trend_agent import TrendPatternAgent
from analyst_agent.verifier.judge import GroundingVerifierAgent

AnalystEventCallback = Callable[[AnalystJobEvent], Awaitable[None]]


class DataAnalystAgent:
    """
    Autonomous 5-Stage Closed-Loop Data Analysis & Multi-Skill Processing Agent:
    - Stage 1 (Outer Loop Buffer): 0-token cleaning, numeric parsing, content_hash deduplication, mechanical stats.
    - Stage 2 (Chief of Staff Coordinator): Forest-view planning & Reference Project context loading.
    - Stage 3 (Constrained Inner Loop): Specialist Sub-Agents + Multi-Skill Engine (12 built-in & custom skills).
    - Stage 4 (Independent Verifier & Self-Healing): Audits `_meta.source_url` citations and triggers self-healing loops.
    - Stage 5 (Publisher): Publishes `analysis.json`, `insights.md`, `insights.html`, and per-skill interactive artifacts.
    """

    def __init__(
        self,
        settings: Optional[AnalystSettings] = None,
        llm_client: Optional[AnalystLLMClient] = None,
        rescrape_callback: Optional[RescrapeCallback] = None,
        event_callback: Optional[AnalystEventCallback] = None,
    ) -> None:
        self._settings = settings or get_analyst_settings()
        self._settings.ensure_dirs()
        self._llm = llm_client
        self._rescrape_cb = rescrape_callback
        self._event_cb = event_callback
        self._refinery = RefineryBufferAgent()
        self._skill_registry = SkillRegistry(self._settings)

    async def run(
        self,
        request: AnalysisRequest,
        analysis_id: Optional[str] = None,
        upstream_warnings: Optional[List[str]] = None,
    ) -> AnalysisReport:
        analysis_id = analysis_id or f"analysis_{uuid.uuid4().hex[:10]}"
        if not re.fullmatch(r"[A-Za-z0-9_-]+", analysis_id):
            raise ValueError("analysis_id must contain only letters, digits, underscores or hyphens.")
        started_at = datetime.now(timezone.utc)
        out_dir = self._settings.output_dir / analysis_id
        out_dir.mkdir(parents=True, exist_ok=True)

        warnings: List[str] = list(upstream_warnings or [])
        events: List[AnalystJobEvent] = []

        async def _emit(
            stage: str,
            event_type: str,
            message: str,
            level: str = "info",
            progress_pct: Optional[int] = None,
            **data: Any,
        ) -> None:
            ev = AnalystJobEvent(
                stage=stage,
                event_type=event_type,
                level=level,  # type: ignore[arg-type]
                progress_pct=progress_pct,
                message=message,
                data=data,
            )
            events.append(ev)
            if self._event_cb is not None:
                await self._event_cb(ev)

        async def _forward_ev(ev: AnalystJobEvent) -> None:
            events.append(ev)
            if self._event_cb is not None:
                await self._event_cb(ev)

        # Determine effective mode (0-API-key auto fallback)
        effective_mode = request.mode
        has_creds = self._llm is not None or self._settings.has_llm_credentials(request.llm_model)
        if effective_mode == AnalysisMode.LLM and not has_creds:
            raise ValueError("LLM mode requires credentials for the selected model; use auto or deterministic_only.")
        if effective_mode == AnalysisMode.AUTO and not has_creds:
            effective_mode = AnalysisMode.DETERMINISTIC_ONLY
            warn_msg = "No AI connection configured; switched to deterministic_only mode (0-token mechanical & multi-skill analysis)."
            warnings.append(warn_msg)
            await _emit("system", "warning", warn_msg, level="warning")

        use_llm = effective_mode in (AnalysisMode.AUTO, AnalysisMode.LLM) and has_creds
        llm_client = self._llm
        if use_llm and llm_client is None:
            llm_client = AnalystLLMClient(model=request.llm_model, settings=self._settings)

        observed_llm = ObservedLLMClient(llm_client) if use_llm and llm_client else None
        llm_client = observed_llm
        active_model = llm_client.model if (use_llm and llm_client) else None
        if active_model and active_model.startswith(("codex/", "antigravity/")):
            warnings.append("Account-backed AI uses your provider's account limits. USD totals exclude account-plan usage.")
        total_tokens = 0
        total_cost = 0.0

        await _emit(
            "system",
            "started",
            f"Starting analysis job {analysis_id} (mode={effective_mode.value}, skills={len(request.skills)})",
            progress_pct=5,
            analysis_id=analysis_id,
            skills=request.skills,
        )

        # ------------------------------------------------------------------
        # STAGE 1: Outer Loop Buffer & Mechanical Refinery (0-Token)
        # ------------------------------------------------------------------
        await _emit("stage1_buffer", "progress", f"Loading and refining {len(request.data_sources)} data source(s)...", progress_pct=12)
        items, buffer_summary = self._refinery.refine_and_summarize(request.data_sources)
        warnings.extend(buffer_summary.ingestion_warnings)
        await _emit(
            "stage1_buffer",
            "progress",
            f"Refined {buffer_summary.unique_items_count} unique items (removed {buffer_summary.duplicates_removed} duplicates) across {len(buffer_summary.domains_distribution)} domain(s). Numeric fields: {list(buffer_summary.numeric_stats.keys())}",
            level="success",
            progress_pct=20,
            unique_items=buffer_summary.unique_items_count,
            duplicates_removed=buffer_summary.duplicates_removed,
        )

        ref_project = ReferenceProjectLoader.load(
            reference_path=request.reference_project_path,
            reference_description=request.reference_project_description,
            related_locations=[str(item.get("location")) for item in items if item.get("location")],
        )
        if ref_project:
            await _emit(
                "stage1_buffer",
                "progress",
                f"Loaded Reference Project '{ref_project.name}' (stack: {', '.join(ref_project.tech_stack) or 'general'}, files: {len(ref_project.key_files)})",
                level="success",
                progress_pct=24,
            )

        # ------------------------------------------------------------------
        # STAGE 2: Chief of Staff Coordinator (Forest View & Sub-Agent Plan)
        # ------------------------------------------------------------------
        await _emit("stage2_coordinator", "progress", "Building Stage 2 Chief Coordinator Forest-View plan...", progress_pct=28)
        coordinator = ChiefAnalystCoordinator(llm_client=llm_client)
        plan, c_tokens, c_cost = await coordinator.build_plan(
            request=request,
            buffer_summary=buffer_summary,
            items=items,
            ref_project=ref_project,
            use_llm=use_llm,
        )
        plan.active_skills = list(request.skills) + [cs.skill_id for cs in request.custom_skills]
        total_tokens += c_tokens
        total_cost += c_cost
        await _emit(
            "stage2_coordinator",
            "progress",
            f"Coordinator identified root themes: {plan.root_themes[:5]} | Active skills: {plan.active_skills}",
            level="success",
            progress_pct=35,
        )

        # ------------------------------------------------------------------
        # STAGE 3: Constrained Inner Loop (Specialists + Multi-Skill Engine)
        # ------------------------------------------------------------------
        trend_agent = TrendPatternAgent(llm_client=llm_client)
        enrichment_agent = DeepDiveEnrichmentAgent(
            llm_client=llm_client,
            rescrape_callback=self._rescrape_cb,
        )
        improvement_agent = GapImprovementAgent(llm_client=llm_client)

        if plan.run_enrichment_agent:
            await _emit("stage3_enrichment", "progress", f"Enriching {len(items)} items with semantic tags & categories...", progress_pct=40)
            items, e_tokens, e_cost = await enrichment_agent.enrich_items(
                items=items,
                goal=request.goal,
                use_llm=use_llm,
                enable_deep_rescrape=request.enable_deep_rescrape,
            )
            total_tokens += e_tokens
            total_cost += e_cost
            if any(it.get("_meta", {}).get("deep_rescrape") for it in items):
                items, buffer_summary = self._refinery.refine_items(
                    items, buffer_summary.source_files, buffer_summary.source_job_ids,
                    previous_summary=buffer_summary,
                )
                plan, _, _ = await coordinator.build_plan(request, buffer_summary, items, ref_project, use_llm=use_llm)
                plan.active_skills = list(request.skills) + [cs.skill_id for cs in request.custom_skills]
            await _emit("stage3_enrichment", "progress", "Completed semantic item enrichment.", level="success", progress_pct=45)

        trends: List[TrendFinding] = []
        gap_matrix: List[GapComparisonItem] = []
        action_items: List[ActionItem] = []
        executive_summary = ""
        healing_feedback: Optional[str] = None
        healing_rounds_used = 0

        # ------------------------------------------------------------------
        # STAGE 4: Core Specialists + Independent Verifier & Self-Healing Loop
        # ------------------------------------------------------------------
        max_rounds = request.max_self_healing_rounds
        verification = None

        for round_idx in range(max_rounds + 1):
            if round_idx > 0:
                healing_rounds_used = round_idx
                await _emit(
                    "stage4_verifier",
                    "warning",
                    f"Self-Healing Round {round_idx}/{max_rounds}: re-running specialists to fix grounding citations...",
                    level="warning",
                )

            await _emit("stage3_trends", "progress", "Running Stage 3A Trend & Pattern Specialist...")
            trends, t_tokens, t_cost = await trend_agent.analyze(
                items=items,
                buffer_summary=buffer_summary,
                plan=plan,
                goal=request.goal,
                use_llm=use_llm,
                healing_feedback=healing_feedback,
            )
            total_tokens += t_tokens
            total_cost += t_cost

            await _emit("stage3_improvement", "progress", "Running Stage 3C Gap Matrix & Improvement Specialist...")
            gap_matrix, action_items, executive_summary, i_tokens, i_cost = (
                await improvement_agent.analyze_and_propose(
                    items=items,
                    buffer_summary=buffer_summary,
                    trends=trends,
                    plan=plan,
                    goal=request.goal,
                    ref_project=ref_project,
                    use_llm=use_llm,
                    healing_feedback=healing_feedback,
                )
            )
            total_tokens += i_tokens
            total_cost += i_cost

            await _emit("stage4_verifier", "progress", "Auditing all citations against _meta.source_url ground truth...")
            verification = GroundingVerifierAgent.verify(
                items=items,
                buffer_summary=buffer_summary,
                trends=trends,
                gap_matrix=gap_matrix,
                action_items=action_items,
                ref_project=ref_project,
            )
            if verification.passed:
                await _emit(
                    "stage4_verifier",
                    "verifier",
                    f"Verifier PASSED (Score: {verification.score}/100, {verification.valid_citations_count}/{verification.total_citations_checked} citations verified).",
                    level="success",
                )
                break

            healing_feedback = verification.healing_instructions
            if not use_llm or round_idx == max_rounds:
                warnings.append("Verification rejected unsupported claims; evidence has been preserved for review.")
                break

        # ------------------------------------------------------------------
        # STAGE 3D: Execute All Selected Data Processing Skills on Dataset
        # ------------------------------------------------------------------
        skill_executor = MultiSkillExecutor(
            registry=self._skill_registry,
            llm_client=llm_client,
            event_emitter=_forward_ev,
        )
        skill_results, sk_tokens, sk_cost = await skill_executor.execute_all(
            selected_skill_ids=request.skills,
            custom_skills=request.custom_skills,
            items=items,
            buffer_summary=buffer_summary,
            trends=trends,
            gap_matrix=gap_matrix,
            action_items=action_items,
            goal=request.goal,
            output_dir=out_dir,
            ref_project=ref_project,
            use_llm=use_llm,
            scenario_metric=request.scenario_metric,
            remediation=request.remediation,
        )
        total_tokens += sk_tokens
        total_cost += sk_cost

        for component in (coordinator, enrichment_agent, trend_agent, improvement_agent):
            warnings.extend(component.warnings)
        for result in skill_results.values():
            warnings.extend(result.warnings)
        unchecked = []
        if observed_llm:
            total_tokens = observed_llm.total_tokens
            total_cost = observed_llm.total_cost_usd
            if not observed_llm.successful_calls:
                effective_mode = AnalysisMode.DETERMINISTIC_ONLY
                active_model = None
            elif warnings:
                # Mode records successful use, warnings disclose individual fallbacks.
                effective_mode = AnalysisMode.LLM
            if observed_llm.successful_calls:
                unchecked = ["Coordinator, enrichment, core conclusions and executive summary: LLM narrative meaning."]
        verification = GroundingVerifierAgent.verify(
            items, buffer_summary, trends, gap_matrix, action_items,
            ref_project=ref_project, skill_results=skill_results, unchecked_sections=unchecked,
        )
        profile = crash_profile(items)
        if profile:
            verification.goal_status = "partial"
            verification.goal_gaps = profile.limitations + [
                "Root causes and patch effectiveness require reproduction and regression tests.",
                "Release inclusion requires build or commit evidence; a local patch is not a released fix.",
            ]
            if not ref_project or not ref_project.source_code_excerpts:
                verification.goal_gaps.append("No matching source excerpts were available for code-level investigation.")
            warnings.append("Crash triage is partial: review goal_gaps before acting on remediation or release claims.")
        if not verification.passed:
            warnings.append("Final output failed mechanical integrity checks. See verification details.")
        if verification.unchecked_sections:
            warnings.append("Interpretations are not semantically verified; integrity checks do not establish their truth.")
        warnings = list(dict.fromkeys(warnings))
        await _emit("stage4_verifier", "verifier",
                    f"Final integrity checks: {'PASSED' if verification.passed else 'WARNING'}; scope: {verification.scope}",
                    level="success" if verification.passed else "warning", progress_pct=97)
        completed_at = datetime.now(timezone.utc)

        report = AnalysisReport(
            analysis_id=analysis_id,
            status="completed" if verification.passed and not warnings else "completed_with_warnings",
            effective_mode=effective_mode.value,
            llm_model=active_model,
            started_at=started_at,
            completed_at=completed_at,
            goal=request.goal,
            goal_type=request.goal_type,
            selected_skills=list(skill_results.keys()),
            buffer_summary=buffer_summary,
            reference_project=ref_project,
            coordinator_plan=plan,
            executive_summary=executive_summary,
            trends=trends,
            gap_matrix=gap_matrix,
            action_items=action_items,
            skill_results=skill_results,
            enriched_items=items,
            verification=verification,
            self_healing_rounds_used=healing_rounds_used,
            total_tokens=total_tokens,
            total_cost_usd=total_cost,
            events=events,
            warnings=warnings,
        )

        await _emit("stage5_publisher", "progress", "Writing final reports and artifacts...", progress_pct=98)
        ReportPublisher.publish(
            report=report,
            output_dir=out_dir,
            formats=list(request.export_formats),
        )
        await _emit(
            "stage5_publisher",
            "completed",
            f"Published report & {len(skill_results)} skill outputs to {out_dir}",
            level="success",
            progress_pct=100,
            output_dir=str(out_dir),
            exported_files=report.exported_files,
        )
        return report
