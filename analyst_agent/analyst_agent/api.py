from __future__ import annotations

import asyncio
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.config.models import (
    AnalysisGoalType,
    AnalysisMode,
    AnalysisReport,
    AnalysisRequest,
    AnalystJobEvent,
    EmbeddedScrapeTaskConfig,
    PipelineTaskRequest,
    PipelineTaskResult,
    SkillSpec,
    TaskStepRecord,
    TaskStepStatus,
)
from analyst_agent.config.settings import get_analyst_settings
from analyst_agent.pipeline import TaskManagerAgent
from analyst_agent.skills_engine.registry import SkillRegistry
from analyst_agent.tools import get_analyst_tool_schemas
from analyst_agent.security import allowed_path
from analyst_agent.http_security import ARTIFACT_CSP, COOKIE_NAME, SESSION_TOKEN, access_error

app = FastAPI(
    title="AI Multi-Skill Data Analyst & Improvement Agent API",
    version="0.1.0",
    description="Standalone REST + WebSocket API & Web Workbench for Multi-Skill Data Processing, Embedded Scraper Configs, Browser File Uploads & Real-Time Progress Monitoring",
)

settings = get_analyst_settings()
settings.ensure_dirs()
app.mount("/outputs", StaticFiles(directory=str(settings.output_dir)), name="outputs")

@app.middleware("http")
async def secure_http(request: Request, call_next):
    bootstrap = request.method == "GET" and request.url.path == "/"
    error = access_error(request, settings, bootstrap=bootstrap)
    if error:
        status = 401 if error.startswith("Authentication") else 403
        headers = {"WWW-Authenticate": 'Basic realm="Analyst Workbench"'} if status == 401 and settings.api_token else {}
        return JSONResponse({"detail": error}, status_code=status, headers=headers)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    if bootstrap:
        response.set_cookie(COOKIE_NAME, SESSION_TOKEN, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
    if request.url.path.startswith("/outputs/"):
        response.headers["Content-Security-Policy"] = ARTIFACT_CSP
    return response


def _source_path(value: str, reference: bool = False) -> str:
    roots = settings.allowed_reference_roots if reference else settings.source_roots()
    try:
        target = allowed_path(value, roots)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if target.is_dir() and not reference:
        return _source_path(str(target / "data.json"))
    extensions = {".json", ".csv", ".jsonl", ".md", ".txt"}
    if target.is_file() and target.suffix.lower() not in extensions:
        raise HTTPException(status_code=400, detail="Unsupported source file type.")
    if not target.exists():
        raise HTTPException(status_code=400, detail="Source path does not exist.")
    return str(target)


WEB_UI_PATH = Path(__file__).parent / "web" / "index.html"


class BrowserFileUploadPayload(BaseModel):
    """Browser file upload payload (JSON-based so no multipart form dependency is needed)."""

    filename: str
    content: str


class UnifiedWorkbenchJobRequest(BaseModel):
    """
    Unified request from the Web UI supporting all 3 input options simultaneously:
      1. `data_sources`: Paths to scraper_agent outputs (`data.json` or job dirs) or external files
      2. `scrape_tasks`: Full scraper_agent configurations added via the '+' Scrape Config modal
      3. `urls`: Quick URLs to scrape
    Plus multi-skill selection and output format customization.
    """

    data_sources: List[str] = Field(default_factory=list)
    scrape_tasks: List[EmbeddedScrapeTaskConfig] = Field(default_factory=list)
    urls: List[str] = Field(default_factory=list)
    goal: str = Field(
        default="Analyze key trends, extract actionable insights, and propose concrete improvements."
    )
    extraction_prompt: Optional[str] = None
    goal_type: AnalysisGoalType = AnalysisGoalType.COMPREHENSIVE
    skills: List[str] = Field(
        default_factory=lambda: [
            "executive_report",
            "trend_analysis",
            "chart_power",
            "project_improver",
        ]
    )
    custom_skills: List[SkillSpec] = Field(default_factory=list)
    export_formats: List[Literal["json", "markdown", "html", "csv"]] = Field(
        default_factory=lambda: ["json", "markdown", "html", "csv"]
    )
    mode: AnalysisMode = AnalysisMode.AUTO
    max_pages: int = Field(default=3, ge=1)
    reference_project_path: Optional[str] = None
    reference_project_description: Optional[str] = None
    enable_batch_enrichment: bool = True
    enable_deep_rescrape: bool = False
    max_self_healing_rounds: int = Field(default=2, ge=0, le=5)
    llm_model: Optional[str] = None
    scenario_metric: Optional[str] = None


def _default_pipeline_steps() -> List[TaskStepRecord]:
    return [
        TaskStepRecord(step_id="step_1_scrape", title="1. Scrape Data (_meta)"),
        TaskStepRecord(step_id="step_2_buffer", title="2. Buffer & Clean (0-Token)"),
        TaskStepRecord(step_id="step_3_coordinator", title="3. Chief Coordinator"),
        TaskStepRecord(step_id="step_4_specialists", title="4. Multi-Skill Execution"),
        TaskStepRecord(step_id="step_5_verifier", title="5. Grounding Verifier"),
        TaskStepRecord(step_id="step_6_publish", title="6. Publish Outputs"),
    ]


class AnalystJobRuntime:
    def __init__(self, job_id: str, request: UnifiedWorkbenchJobRequest) -> None:
        self.job_id = job_id
        self.request = request
        self.created_at = datetime.now(timezone.utc)
        self.status: str = "pending"
        self.progress_pct: int = 0
        self.events: List[AnalystJobEvent] = []
        self.steps: List[TaskStepRecord] = _default_pipeline_steps()
        self.report: Optional[AnalysisReport] = None
        self.pipeline_result: Optional[PipelineTaskResult] = None
        self.subscribers: List[asyncio.Queue[Dict[str, Any]]] = []

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        for q in list(self.subscribers):
            await q.put(payload)


MAX_JOBS = 100
JOBS: Dict[str, AnalystJobRuntime] = {}


def _evict_old_jobs() -> None:
    if len(JOBS) < MAX_JOBS:
        return
    terminal = {"completed", "completed_with_warnings", "failed"}
    for jid in list(JOBS.keys()):
        if JOBS[jid].status in terminal:
            JOBS.pop(jid, None)
            if len(JOBS) < MAX_JOBS:
                return


def _discover_scrape_jobs() -> List[Dict[str, Any]]:
    jobs: List[Dict[str, Any]] = []
    candidates = [
        settings.scraper_output_dir.expanduser(),
        Path(__file__).resolve().parents[2] / "scraper_agent" / "outputs",
    ]
    seen_paths = set()
    for base in candidates:
        if not base.exists() or not base.is_dir():
            continue
        for sub in sorted(base.iterdir(), reverse=True):
            data_json = sub / "data.json"
            if sub.is_dir() and data_json.exists():
                resolved = str(data_json.resolve())
                if resolved not in seen_paths:
                    seen_paths.add(resolved)
                    jobs.append({"job_id": sub.name, "path": resolved, "dir": str(sub.resolve())})
    return jobs


@app.get("/", response_class=HTMLResponse)
async def web_ui() -> HTMLResponse:
    if not WEB_UI_PATH.exists():
        return HTMLResponse("<h1>Analyst Agent Web UI not found</h1>", status_code=404)
    return HTMLResponse(WEB_UI_PATH.read_text(encoding="utf-8"))


@app.get("/api/tools/schema")
async def tools_schema() -> List[Dict[str, Any]]:
    return get_analyst_tool_schemas()


@app.get("/api/config/defaults")
async def config_defaults() -> Dict[str, Any]:
    default_model = settings.resolve_default_model()
    available_models = await settings.fetch_live_models()
    if default_model and default_model not in available_models:
        available_models.insert(0, default_model)
    registry = SkillRegistry(settings)
    workspace_root = str(Path(__file__).resolve().parents[2])
    return {
        "has_llm_key": default_model is not None,
        "default_mode": settings.resolve_default_analysis_mode(),
        "default_model": default_model or "",
        "available_models": available_models,
        "skills": [s.model_dump(mode="json") for s in registry.list_all()],
        "available_scrape_jobs": _discover_scrape_jobs(),
        "workspace_root": str(settings.data_dir / "uploads"),
        "allowed_source_roots": [str(p.expanduser().resolve()) for p in settings.source_roots()],
    }


@app.get("/api/models")
async def list_models_api() -> Dict[str, Any]:
    default_model = settings.resolve_default_model()
    models = await settings.fetch_live_models()
    return {
        "has_llm_key": default_model is not None,
        "default_model": default_model or "",
        "models": models,
    }


@app.get("/api/skills")
async def list_skills() -> Dict[str, Any]:
    registry = SkillRegistry(settings)
    return {"skills": [s.model_dump(mode="json") for s in registry.list_all()]}


@app.post("/api/skills/custom")
async def add_custom_skill(spec: SkillSpec) -> Dict[str, Any]:
    registry = SkillRegistry(settings)
    saved = registry.save_custom_skill(spec)
    return {"skill": saved.model_dump(mode="json"), "skills": [s.model_dump(mode="json") for s in registry.list_all()]}


@app.delete("/api/skills/custom/{skill_id}")
async def remove_custom_skill(skill_id: str) -> Dict[str, Any]:
    registry = SkillRegistry(settings)
    deleted = registry.delete_custom_skill(skill_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Custom skill '{skill_id}' not found")
    return {"deleted": True, "skills": [s.model_dump(mode="json") for s in registry.list_all()]}


@app.get("/api/scrape-jobs")
async def list_scrape_jobs_api() -> Dict[str, Any]:
    return {"jobs": _discover_scrape_jobs()}


@app.post("/api/sources/upload")
async def upload_external_source(payload: BrowserFileUploadPayload) -> Dict[str, Any]:
    """Save a file selected via the user's browser file picker (.json, .csv, .jsonl, .md) and return its server path."""
    settings.ensure_dirs()
    uploads_dir = settings.data_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    if len(payload.content.encode("utf-8")) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Uploaded source exceeds the configured size limit.")
    if Path(payload.filename).suffix.lower() not in {".json", ".jsonl", ".csv", ".md", ".txt"}:
        raise HTTPException(status_code=400, detail="Unsupported upload type.")
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(payload.filename).name) or "uploaded_data.json"
    stamped_name = f"{uuid.uuid4().hex[:6]}_{safe_name}"
    dest = uploads_dir / stamped_name
    dest.write_text(payload.content, encoding="utf-8")
    return {
        "filename": payload.filename,
        "saved_path": str(dest.resolve()),
        "size_bytes": len(payload.content.encode("utf-8")),
    }


@app.get("/api/fs/browse")
async def browse_local_filesystem(
    path: Optional[str] = Query(default=None, description="Directory path to list"),
) -> Dict[str, Any]:
    """Browse local directories and data files (.json, .csv, .jsonl, .md) from the Web UI."""
    roots = settings.source_roots()
    default_root = settings.data_dir / "uploads"
    default_root.mkdir(parents=True, exist_ok=True)
    try:
        target = allowed_path(path or str(default_root), roots)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not target.exists():
        raise HTTPException(status_code=404, detail="Directory not found.")
    if target.is_file():
        target = target.parent

    entries: List[Dict[str, Any]] = []
    allowed_exts = {".json", ".csv", ".jsonl", ".md", ".txt"}
    try:
        for item in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            try:
                allowed_path(str(item), roots)
            except PermissionError:
                continue
            if item.name.startswith(".") and item.name not in (".env.example",):
                continue
            if item.is_dir():
                has_data_json = (item / "data.json").exists()
                entries.append(
                    {
                        "name": item.name,
                        "path": str(item.resolve()),
                        "is_dir": True,
                        "is_scrape_job": has_data_json,
                    }
                )
            elif item.is_file() and item.suffix.lower() in allowed_exts:
                entries.append(
                    {
                        "name": item.name,
                        "path": str(item.resolve()),
                        "is_dir": False,
                        "is_scrape_job": item.name == "data.json",
                    }
                )
    except PermissionError:
        pass

    try:
        parent_path = str(allowed_path(str(target.parent), roots)) if target.parent != target else None
    except PermissionError:
        parent_path = None
    return {
        "current_path": str(target.resolve()),
        "parent_path": parent_path,
        "entries": entries[:150],
    }


@app.get("/api/jobs")
async def list_all_jobs() -> Dict[str, Any]:
    """Return summary of all active and completed jobs in this workbench session."""
    summaries = []
    for jid, rt in reversed(list(JOBS.items())):
        summaries.append(
            {
                "job_id": jid,
                "status": rt.status,
                "progress_pct": rt.progress_pct,
                "goal": rt.request.goal,
                "skills": rt.request.skills,
                "scrape_tasks_count": len(rt.request.scrape_tasks) + (1 if rt.request.urls else 0),
                "data_sources_count": len(rt.request.data_sources),
                "created_at": rt.created_at.isoformat(),
                "events_count": len(rt.events),
            }
        )
    return {"jobs": summaries}


@app.post("/api/jobs")
async def create_job(request: UnifiedWorkbenchJobRequest) -> Dict[str, str]:
    if not request.data_sources and not request.scrape_tasks and not request.urls:
        raise HTTPException(
            status_code=400,
            detail="Please provide at least one input: scraper_agent output path, '+' Scrape Task config, or uploaded file.",
        )
    request = request.model_copy(deep=True)
    request.data_sources = [_source_path(path) for path in request.data_sources]
    if request.reference_project_path:
        request.reference_project_path = _source_path(request.reference_project_path, reference=True)
    # Validate before scheduling, so invalid requests receive a useful HTTP response.
    try:
        PipelineTaskRequest(existing_data_sources=request.data_sources, **request.model_dump(exclude={"data_sources"}))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid pipeline parameters.") from exc
    if request.mode == AnalysisMode.LLM and not settings.has_llm_credentials(request.llm_model):
        raise HTTPException(status_code=400, detail="LLM mode requires configured credentials.")
    _evict_old_jobs()
    if len(JOBS) >= MAX_JOBS:
        raise HTTPException(status_code=429, detail="Too many active jobs.")
    job_id = f"analysis_{uuid.uuid4().hex[:10]}"
    runtime = AnalystJobRuntime(job_id, request)
    JOBS[job_id] = runtime

    async def _update_step_from_stage(stage: str, status: TaskStepStatus, summary: str = "") -> None:
        stage_to_idx = {
            "stage1_scraper": 0,
            "stage1_buffer": 1,
            "stage2_coordinator": 2,
            "stage3_enrichment": 3,
            "stage3_trends": 3,
            "stage3_improvement": 3,
            "stage4_verifier": 4,
            "stage5_publisher": 5,
        }
        idx = stage_to_idx.get(stage)
        if idx is None and stage.startswith("skill:"):
            idx = 3
        if idx is not None:
            for prev_i in range(idx):
                if runtime.steps[prev_i].status == TaskStepStatus.RUNNING:
                    runtime.steps[prev_i].status = TaskStepStatus.COMPLETED
            runtime.steps[idx].status = status
            if summary:
                runtime.steps[idx].summary = summary
            await runtime.broadcast(
                {"type": "step", "steps": [s.model_dump(mode="json") for s in runtime.steps]}
            )

    async def _on_event(ev: AnalystJobEvent) -> None:
        runtime.events.append(ev)
        if ev.progress_pct is not None:
            runtime.progress_pct = max(runtime.progress_pct, ev.progress_pct)
        await runtime.broadcast(
            {
                "type": "event",
                "event": ev.model_dump(mode="json"),
                "progress_pct": runtime.progress_pct,
            }
        )
        if ev.event_type == "completed":
            await _update_step_from_stage("stage5_publisher", TaskStepStatus.COMPLETED, ev.message)
        elif ev.event_type == "error":
            await _update_step_from_stage(ev.stage, TaskStepStatus.FAILED, ev.message)
        else:
            await _update_step_from_stage(ev.stage, TaskStepStatus.RUNNING, ev.message)

    async def _on_step(step: TaskStepRecord) -> None:
        existing_ids = {s.step_id: idx for idx, s in enumerate(runtime.steps)}
        if step.step_id in existing_ids:
            runtime.steps[existing_ids[step.step_id]] = step
        else:
            runtime.steps.append(step)
        await runtime.broadcast(
            {
                "type": "step",
                "step": step.model_dump(mode="json"),
                "steps": [s.model_dump(mode="json") for s in runtime.steps],
            }
        )

    async def _runner() -> None:
        runtime.status = "running"
        try:
            manager = TaskManagerAgent(
                settings=settings,
                step_callback=_on_step,
                event_callback=_on_event,
            )
            p_req = PipelineTaskRequest(
                urls=request.urls,
                scrape_tasks=request.scrape_tasks,
                existing_data_sources=request.data_sources,
                goal=request.goal,
                extraction_prompt=request.extraction_prompt,
                goal_type=request.goal_type,
                skills=request.skills,
                custom_skills=request.custom_skills,
                export_formats=request.export_formats,
                mode=request.mode,
                max_pages=request.max_pages,
                reference_project_path=request.reference_project_path,
                reference_project_description=request.reference_project_description,
                enable_batch_enrichment=request.enable_batch_enrichment,
                enable_deep_rescrape=request.enable_deep_rescrape,
                max_self_healing_rounds=request.max_self_healing_rounds,
                llm_model=request.llm_model,
                scenario_metric=request.scenario_metric,
            )
            p_res = await manager.run_task(p_req, task_id=job_id)
            runtime.pipeline_result = p_res
            runtime.steps = p_res.steps
            runtime.report = p_res.analysis_report
            runtime.status = p_res.status
            runtime.progress_pct = 100

            await runtime.broadcast(
                {
                    "type": "completed",
                    "status": runtime.status,
                    "progress_pct": 100,
                    "report": runtime.report.model_dump(mode="json") if runtime.report else None,
                    "steps": [s.model_dump(mode="json") for s in runtime.steps],
                }
            )
        except Exception as exc:
            runtime.status = "failed"
            err_ev = AnalystJobEvent(
                stage="system",
                event_type="error",
                level="error",
                message=f"Job failed: {exc}",
            )
            runtime.events.append(err_ev)
            await runtime.broadcast({"type": "event", "event": err_ev.model_dump(mode="json")})
            await runtime.broadcast({"type": "failed", "error": str(exc)})

    asyncio.create_task(_runner())
    return {"job_id": job_id, "status": runtime.status}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str) -> Dict[str, Any]:
    runtime = JOBS.get(job_id)
    if not runtime:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": job_id,
        "status": runtime.status,
        "progress_pct": runtime.progress_pct,
        "events": [e.model_dump(mode="json") for e in runtime.events],
        "steps": [s.model_dump(mode="json") for s in runtime.steps],
        "report": runtime.report.model_dump(mode="json") if runtime.report else None,
    }


@app.websocket("/ws/jobs/{job_id}")
async def job_ws(websocket: WebSocket, job_id: str) -> None:
    if access_error(websocket, settings):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    runtime = JOBS.get(job_id)
    if not runtime:
        await websocket.send_json({"type": "error", "message": "Job not found"})
        await websocket.close()
        return

    q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
    runtime.subscribers.append(q)
    try:
        for ev in runtime.events:
            await websocket.send_json(
                {
                    "type": "event",
                    "event": ev.model_dump(mode="json"),
                    "progress_pct": runtime.progress_pct,
                }
            )
        if runtime.steps:
            await websocket.send_json(
                {"type": "step", "steps": [s.model_dump(mode="json") for s in runtime.steps]}
            )
        if runtime.report or runtime.status in ("completed", "completed_with_warnings", "failed"):
            await websocket.send_json(
                {
                    "type": "completed" if runtime.report else "failed",
                    "status": runtime.status,
                    "progress_pct": runtime.progress_pct,
                    "report": runtime.report.model_dump(mode="json") if runtime.report else None,
                    "steps": [s.model_dump(mode="json") for s in runtime.steps],
                }
            )
            return

        while True:
            msg = await q.get()
            await websocket.send_json(msg)
            if msg.get("type") in ("completed", "failed"):
                break
    except WebSocketDisconnect:
        pass
    finally:
        if q in runtime.subscribers:
            runtime.subscribers.remove(q)
