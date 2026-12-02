from __future__ import annotations

import json
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from analyst_agent.agent import AnalystEventCallback, DataAnalystAgent
from analyst_agent.config.models import (
    AnalysisMode,
    AnalysisRequest,
    AnalystJobEvent,
    EmbeddedScrapeTaskConfig,
    PipelineTaskRequest,
    PipelineTaskResult,
    TaskStepRecord,
    TaskStepStatus,
)
from analyst_agent.config.settings import AnalystSettings, get_analyst_settings
from analyst_agent.specialists.llm_client import AnalystLLMClient

StepEventCallback = Callable[[TaskStepRecord], Awaitable[None]]


def _ensure_scraper_agent_importable() -> None:
    """Locate sibling `scraper_agent` repo automatically if not already on sys.path."""
    try:
        import scraper_agent  # noqa: F401
        return
    except ImportError:
        pass
    candidate = Path(__file__).resolve().parents[2] / "scraper_agent"
    if candidate.exists() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


class TaskManagerAgent:
    """
    Master End-to-End Task Manager Agent:
    Manages the full lifecycle from a single user request to the final verified report:
      [Step 1] Outer-Loop Web Scraping (`WebScrapingAgent` -> `data.json` with `_meta.source_url`)
      [Step 2] Stage 1 Mechanical Buffer & Refinery + Reference Project Loader
      [Step 3] Stage 2 Chief of Staff Coordinator (Forest View & Specialist Plan)
      [Step 4] Stage 3 Specialist Sub-Agents (Trend, Deep-Dive Re-Scrape via `_meta.source_url`, Gap & Improvement)
      [Step 5] Stage 4 Independent Grounding Verifier & Self-Healing Loop
      [Step 6] Stage 5 Final Deliverables Packaging (`task_manifest.json`, `analysis.json`, `insights.md`, `insights.html`)
    """

    def __init__(
        self,
        settings: Optional[AnalystSettings] = None,
        llm_client: Optional[AnalystLLMClient] = None,
        scraper_agent_instance: Optional[Any] = None,
        step_callback: Optional[StepEventCallback] = None,
        event_callback: Optional[AnalystEventCallback] = None,
        scrape_auth_callback: Optional[Callable[[Any], Awaitable[Any]]] = None,
    ) -> None:
        self._settings = settings or get_analyst_settings()
        self._settings.ensure_dirs()
        self._llm = llm_client
        self._scraper_agent = scraper_agent_instance
        self._step_cb = step_callback
        self._event_cb = event_callback
        self._scrape_auth_cb = scrape_auth_callback

    async def _notify_step(self, step: TaskStepRecord) -> None:
        if self._step_cb is not None:
            await self._step_cb(step)

    async def _deep_rescrape_single_url(self, url: str, prompt: str) -> Optional[Dict[str, Any]]:
        """Callback wired into Stage 3B DeepDiveEnrichmentAgent to re-scrape sparse `_meta.source_url` links."""
        _ensure_scraper_agent_importable()
        try:
            from scraper_agent.agent import WebScrapingAgent
            from scraper_agent.config.models import (
                AuthConfig,
                AuthMode,
                CrawlJobRequest,
                CrawlParams,
                ExtractionConfig,
                ExtractionMode,
                PaginationConfig,
                PaginationMode,
            )

            scraper = self._scraper_agent or WebScrapingAgent(auth_callback=self._scrape_auth_cb)
            req = CrawlJobRequest(
                urls=[url],  # type: ignore[arg-type]
                auth=AuthConfig(mode=AuthMode.AUTO),
                pagination=PaginationConfig(mode=PaginationMode.NONE),
                params=CrawlParams(max_pages=1, total_timeout_s=45, delay_between_pages_s=0.0, capture_screenshots=False),
                extraction=ExtractionConfig(mode=ExtractionMode.AUTO, prompt=prompt),
                export_formats=["json"],
            )
            rep = await scraper.run(req)
            if rep.items:
                return rep.items[0]
        except Exception:
            return None
        return None

    async def run_task(
        self,
        request: PipelineTaskRequest,
        task_id: Optional[str] = None,
    ) -> PipelineTaskResult:
        task_id = task_id or f"task_{uuid.uuid4().hex[:10]}"
        if not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
            raise ValueError("task_id must contain only letters, digits, underscores or hyphens.")
        if request.mode == AnalysisMode.LLM and self._llm is None and not self._settings.has_llm_credentials(request.llm_model):
            raise ValueError("LLM mode requires configured credentials.")
        started_at = datetime.now(timezone.utc)
        t_start = time.monotonic()

        steps: List[TaskStepRecord] = [
            TaskStepRecord(step_id="step_1_scrape", title="Stage 1A: Web Scraping & Provenance (_meta) Capture"),
            TaskStepRecord(step_id="step_2_buffer", title="Stage 1B: 0-Token Refinery Buffer & Reference Project Load"),
            TaskStepRecord(step_id="step_3_coordinator", title="Stage 2: Chief Coordinator Forest-View Planning"),
            TaskStepRecord(step_id="step_4_specialists", title="Stage 3: Specialist Sub-Agents (Trend, Deep-Dive, Improvement)"),
            TaskStepRecord(step_id="step_5_verifier", title="Stage 4: Grounding Verifier & Self-Healing Loop"),
            TaskStepRecord(step_id="step_6_publish", title="Stage 5: Final Report & Action Backlog Publishing"),
        ]

        data_sources: List[str] = list(request.existing_data_sources)
        scrape_job_id: Optional[str] = None
        scrape_data_json: Optional[str] = None
        errors: List[str] = []

        # ------------------------------------------------------------------
        # STEP 1: Scrape target URLs or Embedded Scrape Tasks if provided
        # ------------------------------------------------------------------
        step1 = steps[0]
        effective_scrape_tasks: List[EmbeddedScrapeTaskConfig] = list(request.scrape_tasks)
        if request.urls:
            effective_scrape_tasks.insert(
                0,
                EmbeddedScrapeTaskConfig(
                    task_label="Primary URL Scrape",
                    urls=request.urls,
                    extract_mode="markdown_only" if request.mode == AnalysisMode.DETERMINISTIC_ONLY else "auto",
                    prompt=request.extraction_prompt or f"Extract structured records for goal: {request.goal}",
                    pagination_mode=request.pagination_mode,  # type: ignore[arg-type]
                    max_pages=request.max_pages,
                    max_items=request.max_items,
                    total_timeout_s=request.total_timeout_s,
                    auth_mode=request.auth_mode,  # type: ignore[arg-type]
                    profile_name=request.profile_name,
                    headless=request.headless,
                    llm_model=request.llm_model,
                ),
            )

        if effective_scrape_tasks:
            step1.status = TaskStepStatus.RUNNING
            await self._notify_step(step1)
            s1_t0 = time.monotonic()
            total_scraped_items = 0
            total_scraped_pages = 0
            scraped_job_ids: List[str] = []
            try:
                _ensure_scraper_agent_importable()
                from scraper_agent.agent import WebScrapingAgent
                from scraper_agent.config.models import (
                    AuthConfig,
                    AuthMode,
                    CrawlJobRequest,
                    CrawlParams,
                    ExtractionConfig,
                    ExtractionMode,
                    PaginationConfig,
                    PaginationMode,
                )

                for t_idx, st_cfg in enumerate(effective_scrape_tasks, start=1):
                    if self._event_cb:
                        await self._event_cb(
                            AnalystJobEvent(
                                stage="stage1_scraper",
                                event_type="progress",
                                progress_pct=min(10, t_idx * 4),
                                message=f"[Scrape Task {t_idx}/{len(effective_scrape_tasks)}] Running '{st_cfg.task_label}' on {len(st_cfg.urls)} URL(s) (mode={st_cfg.extract_mode}, max_pages={st_cfg.max_pages})...",
                            )
                        )

                    async def _on_scraper_ev(sev: Any) -> None:
                        if self._event_cb:
                            source_type = getattr(sev, "event_type", "progress")
                            is_error = source_type in {"failed", "page_error"}
                            is_warning = source_type in {"warning", "timeout"}
                            await self._event_cb(
                                AnalystJobEvent(
                                    stage="stage1_scraper",
                                    event_type="error" if is_error else "warning" if is_warning else "progress",
                                    level="error" if is_error else "warning" if is_warning else "info",
                                    message=f"[{st_cfg.task_label}] {getattr(sev, 'message', str(sev))}",
                                )
                            )

                    crawl_req = CrawlJobRequest(
                        urls=st_cfg.urls,  # type: ignore[arg-type]
                        auth=AuthConfig(
                            mode=AuthMode(st_cfg.auth_mode),
                            profile_name=st_cfg.profile_name,
                            username=st_cfg.username,
                            password=st_cfg.password,
                            totp_secret=st_cfg.totp_secret,
                            allowed_origins=st_cfg.auth_allowed_origins,
                        ),
                        pagination=PaginationConfig(
                            mode=PaginationMode(st_cfg.pagination_mode),
                            start_page=st_cfg.start_page,
                            end_page=st_cfg.end_page,
                            url_pattern=st_cfg.url_pattern,
                            next_button_selector=st_cfg.next_button_selector,
                        ),
                        params=CrawlParams(
                            max_pages=st_cfg.max_pages,
                            max_items=st_cfg.max_items,
                            total_timeout_s=st_cfg.total_timeout_s,
                            page_timeout_ms=st_cfg.page_timeout_ms,
                            delay_between_pages_s=st_cfg.delay_between_pages_s,
                            headless=st_cfg.headless,
                            use_cache=st_cfg.use_cache,
                        ),
                        extraction=ExtractionConfig(
                            mode=ExtractionMode(st_cfg.extract_mode),
                            prompt=st_cfg.prompt,
                            css_selectors=st_cfg.css_selectors,
                            llm_model=st_cfg.llm_model or request.llm_model,
                            allow_empty=st_cfg.allow_empty,
                        ),
                        export_formats=["json", "csv", "markdown", "html"],
                    )
                    scraper = self._scraper_agent or WebScrapingAgent(
                        event_callback=_on_scraper_ev, auth_callback=self._scrape_auth_cb,
                    )
                    sub_job_id = f"scrape_{task_id}" if len(effective_scrape_tasks) == 1 else f"scrape_{task_id}_{t_idx}"
                    crawl_report = await scraper.run(crawl_req, job_id=sub_job_id)
                    scrape_status = getattr(crawl_report, "status", "completed")
                    scrape_status = getattr(scrape_status, "value", scrape_status)
                    if scrape_status == "failed":
                        details = list(dict.fromkeys(
                            getattr(crawl_report, "errors", []) + getattr(crawl_report, "warnings", [])
                        ))
                        raise RuntimeError("Scraper returned failed status. " + " | ".join(details[:4]))
                    if scrape_status != "completed" or getattr(crawl_report, "errors", []) or getattr(crawl_report, "warnings", []):
                        errors.append(f"Scrape task {t_idx} returned partial results or warnings.")
                    scraped_job_ids.append(crawl_report.job_id)
                    total_scraped_items += len(crawl_report.items)
                    total_scraped_pages += crawl_report.telemetry.pages_succeeded
                    s_json = crawl_report.exported_files.get("json")
                    if s_json:
                        data_sources.insert(0, s_json)
                        scrape_data_json = s_json
                    elif crawl_report.output_dir:
                        data_sources.insert(0, crawl_report.output_dir)

                scrape_job_id = ",".join(scraped_job_ids)
                step1.duration_s = round(time.monotonic() - s1_t0, 2)
                step1.status = TaskStepStatus.COMPLETED
                step1.summary = (
                    f"Executed {len(effective_scrape_tasks)} scrape task(s): extracted {total_scraped_items} items across "
                    f"{total_scraped_pages} page(s) (job_id={scrape_job_id})."
                )
                step1.artifact_path = scrape_data_json
                await self._notify_step(step1)
            except Exception as exc:
                step1.duration_s = round(time.monotonic() - s1_t0, 2)
                step1.status = TaskStepStatus.FAILED
                step1.summary = f"Scraping failed: {exc}"
                errors.append(step1.summary)
                await self._notify_step(step1)
                if not data_sources:
                    return PipelineTaskResult(
                        task_id=task_id,
                        status="failed",
                        started_at=started_at,
                        completed_at=datetime.now(timezone.utc),
                        total_duration_s=round(time.monotonic() - t_start, 2),
                        goal=request.goal,
                        steps=steps,
                        errors=errors,
                    )
        else:
            step1.status = TaskStepStatus.SKIPPED
            step1.summary = f"Using {len(data_sources)} existing/external data source(s) without new scraping."
            await self._notify_step(step1)

        # ------------------------------------------------------------------
        # STEPS 2..6: Execute DataAnalystAgent (wired with deep-rescrape callback)
        # ------------------------------------------------------------------
        active_idx = 1
        stage_started = time.monotonic()
        steps[active_idx].status = TaskStepStatus.RUNNING
        await self._notify_step(steps[active_idx])

        async def _analysis_event(event: AnalystJobEvent) -> None:
            nonlocal active_idx, stage_started
            mapping = {"stage1_buffer": 1, "stage2_coordinator": 2,
                       "stage3_enrichment": 3, "stage3_trends": 3, "stage3_improvement": 3,
                       "stage4_verifier": 4, "stage5_publisher": 5}
            idx = 3 if event.stage.startswith("skill:") else mapping.get(event.stage)
            if idx is not None and idx != active_idx:
                steps[active_idx].duration_s += time.monotonic() - stage_started
                steps[active_idx].status = TaskStepStatus.COMPLETED
                await self._notify_step(steps[active_idx])
                active_idx, stage_started = idx, time.monotonic()
                steps[idx].status = TaskStepStatus.RUNNING
                await self._notify_step(steps[idx])
            if self._event_cb:
                await self._event_cb(event)

        async def _rescrape_cb(target_url: str) -> Optional[Dict[str, Any]]:
            return await self._deep_rescrape_single_url(target_url, request.goal)

        analyst = DataAnalystAgent(
            settings=self._settings,
            llm_client=self._llm,
            rescrape_callback=_rescrape_cb if request.enable_deep_rescrape else None,
            event_callback=_analysis_event,
        )
        analysis_req = AnalysisRequest(
            data_sources=data_sources,
            goal=request.goal,
            goal_type=request.goal_type,
            skills=request.skills,
            custom_skills=request.custom_skills,
            mode=request.mode,
            reference_project_path=request.reference_project_path,
            reference_project_description=request.reference_project_description,
            enable_batch_enrichment=request.enable_batch_enrichment,
            enable_deep_rescrape=request.enable_deep_rescrape,
            max_self_healing_rounds=request.max_self_healing_rounds,
            llm_model=request.llm_model,
            export_formats=request.export_formats,
            scenario_metric=request.scenario_metric,
            remediation=request.remediation,
        )

        try:
            analysis_id = task_id if task_id.startswith("analysis_") else f"analysis_{task_id}"
            analysis_report = await analyst.run(analysis_req, analysis_id=analysis_id, upstream_warnings=errors)
        except Exception as exc:
            steps[active_idx].duration_s += time.monotonic() - stage_started
            steps[active_idx].status = TaskStepStatus.FAILED
            steps[active_idx].summary = f"Analysis failed ({type(exc).__name__}): {exc}"
            errors.append(steps[active_idx].summary)
            for step in steps[1:]:
                if step.status == TaskStepStatus.PENDING:
                    step.status = TaskStepStatus.SKIPPED
                await self._notify_step(step)
            return PipelineTaskResult(
                task_id=task_id, status="failed", started_at=started_at,
                completed_at=datetime.now(timezone.utc), total_duration_s=round(time.monotonic() - t_start, 2),
                goal=request.goal, steps=steps, errors=errors,
                scrape_job_id=scrape_job_id, scrape_data_json=scrape_data_json,
            )
        steps[active_idx].duration_s += time.monotonic() - stage_started
        for step in steps[1:]:
            step.duration_s = round(step.duration_s, 3)

        # Populate granular completion records for Steps 2..6 from the completed AnalysisReport
        b = analysis_report.buffer_summary
        p = analysis_report.coordinator_plan
        v = analysis_report.verification

        steps[1].status = TaskStepStatus.COMPLETED
        steps[1].summary = (
            f"Normalized {b.unique_items_count} unique records ({b.duplicates_removed} dups removed), "
            f"computed stats for {len(b.numeric_stats)} numeric field(s)."
        )

        steps[2].status = TaskStepStatus.COMPLETED
        steps[2].summary = (
            f"Identified themes {p.root_themes[:4]} "
            + (f"with Reference Project '{analysis_report.reference_project.name}'." if analysis_report.reference_project else "(Standalone mode).")
        )

        steps[3].status = TaskStepStatus.COMPLETED
        steps[3].summary = (
            f"Generated {len(analysis_report.trends)} trend(s), "
            f"{len(analysis_report.gap_matrix)} gap comparison(s), and "
            f"{len(analysis_report.action_items)} action item(s)."
        )

        steps[4].status = TaskStepStatus.COMPLETED if v.passed else TaskStepStatus.FAILED
        steps[4].summary = (
            f"Verifier {'PASSED' if v.passed else 'WARN'} ({v.score}/100) — "
            f"{v.valid_citations_count}/{v.total_citations_checked} _meta.source_url citations verified "
            f"(Self-healing rounds: {analysis_report.self_healing_rounds_used})."
        )

        steps[5].status = TaskStepStatus.COMPLETED
        steps[5].summary = f"Exported {', '.join(analysis_report.exported_files.keys())} to {analysis_report.output_dir}."
        steps[5].artifact_path = analysis_report.exported_files.get("markdown") or analysis_report.output_dir

        for s in steps[1:]:
            await self._notify_step(s)

        completed_at = datetime.now(timezone.utc)
        total_dur = round(time.monotonic() - t_start, 2)
        manifest_path: Optional[str] = None
        if analysis_report.output_dir:
            manifest_file = Path(analysis_report.output_dir) / "task_manifest.json"
            manifest_path = str(manifest_file)

        result = PipelineTaskResult(
            task_id=task_id,
            status="completed_with_warnings" if errors and analysis_report.status == "completed" else analysis_report.status,
            started_at=started_at,
            completed_at=completed_at,
            total_duration_s=total_dur,
            goal=request.goal,
            scrape_job_id=scrape_job_id,
            scrape_data_json=scrape_data_json,
            steps=steps,
            analysis_report=analysis_report,
            manifest_path=manifest_path,
            errors=errors,
        )

        if manifest_path:
            Path(manifest_path).write_text(
                json.dumps(result.model_dump(mode="json"), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

        return result
