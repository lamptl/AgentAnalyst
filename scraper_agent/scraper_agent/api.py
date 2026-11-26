from __future__ import annotations

import asyncio
import hashlib
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from scraper_agent.agent import WebScrapingAgent
from scraper_agent.config.models import (
    AuthChallenge,
    AuthResolution,
    CrawlJobRequest,
    CrawlReport,
    JobEvent,
    JobStatus,
)
from scraper_agent.config.settings import get_settings
from scraper_agent.tools import get_agent_tool_schemas
from scraper_agent.http_security import ARTIFACT_CSP, COOKIE_NAME, WorkbenchSecurity

app = FastAPI(
    title="AI Web Browser Scraping Agent API",
    version="0.1.0",
    description="REST + WebSocket API for Web Scraping Agent with HITL Auth & Reporting",
)

settings = get_settings()
settings.ensure_dirs()
app.mount("/outputs", StaticFiles(directory=str(settings.output_dir)), name="outputs")

security = WorkbenchSecurity()
ARTIFACT_OWNERS: Dict[str, str] = {}
TASKS = set()


@app.middleware("http")
async def secure_http(request: Request, call_next):
    bootstrap = request.method == "GET" and request.url.path == "/"
    owner, error, new_cookie = security.authenticate(request, settings, bootstrap=bootstrap)
    if error:
        status = 401 if error.startswith("Authentication") else 403
        return JSONResponse({"detail": error}, status_code=status,
                            headers={"WWW-Authenticate": 'Basic realm="Scraper Workbench"'} if status == 401 else {})
    request.state.owner = owner
    if request.url.path.startswith("/outputs/"):
        parts = request.url.path.split("/")
        if len(parts) < 4 or ARTIFACT_OWNERS.get(parts[2]) != owner or any(part.startswith(".") for part in parts[2:]):
            return JSONResponse({"detail": "Artifact not found"}, status_code=404)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if new_cookie:
        response.set_cookie(COOKIE_NAME, new_cookie, httponly=True, samesite="strict", max_age=12 * 3600,
                            secure=request.url.scheme == "https")
    if request.url.path.startswith("/outputs/"):
        response.headers["Content-Security-Policy"] = ARTIFACT_CSP
    return response


def owned_runtime(job_id: str, owner: str):
    runtime = JOBS.get(job_id)
    if runtime is None or runtime.owner != owner:
        raise HTTPException(status_code=404, detail="Job not found")
    return runtime


WEB_UI_PATH = Path(__file__).parent / "web" / "index.html"


class JobRuntime:
    def __init__(self, job_id: str, request: CrawlJobRequest, owner: str = "") -> None:
        self.owner = owner
        self.job_id = job_id
        self.request = request
        self.status: JobStatus = JobStatus.PENDING
        self.events: List[JobEvent] = []
        self.report: Optional[CrawlReport] = None
        self.pending_challenge: Optional[AuthChallenge] = None
        self._auth_future: Optional[asyncio.Future[AuthResolution]] = None
        self.subscribers: List[asyncio.Queue[Dict[str, Any]]] = []

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        for q in list(self.subscribers):
            await q.put(payload)


MAX_JOBS = 100
JOBS: Dict[str, JobRuntime] = {}


def _evict_old_jobs() -> None:
    """Keep in-memory job store bounded by removing oldest finished jobs."""
    if len(JOBS) < MAX_JOBS:
        return
    terminal = {JobStatus.COMPLETED, JobStatus.PARTIAL, JobStatus.FAILED, JobStatus.TIMEOUT}
    for jid in list(JOBS.keys()):
        if JOBS[jid].status in terminal:
            JOBS.pop(jid, None)
            ARTIFACT_OWNERS.pop(jid, None)
            if len(JOBS) < MAX_JOBS:
                return


@app.get("/", response_class=HTMLResponse)
async def web_ui() -> HTMLResponse:
    if not WEB_UI_PATH.exists():
        return HTMLResponse("<h1>Web UI not found</h1>", status_code=404)
    return HTMLResponse(WEB_UI_PATH.read_text(encoding="utf-8"))


@app.get("/api/tools/schema")
async def tools_schema() -> List[Dict[str, Any]]:
    return get_agent_tool_schemas()


@app.get("/api/config/defaults")
async def config_defaults() -> Dict[str, Any]:
    default_model = settings.resolve_default_model()
    available_models = await settings.fetch_live_models()
    if default_model and default_model not in available_models:
        available_models.insert(0, default_model)
    return {
        "has_llm_key": default_model is not None,
        "default_extract_mode": settings.resolve_default_extraction_mode(),
        "default_model": default_model or "",
        "available_models": available_models,
    }


@app.post("/api/jobs")
async def create_job(request: CrawlJobRequest, http_request: Request) -> Dict[str, str]:
    _evict_old_jobs()
    if len(JOBS) >= MAX_JOBS:
        raise HTTPException(status_code=429, detail="Too many active jobs")
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    runtime = JobRuntime(job_id, request, http_request.state.owner)
    ARTIFACT_OWNERS[job_id] = runtime.owner
    JOBS[job_id] = runtime

    async def _on_event(ev: JobEvent) -> None:
        runtime.events.append(ev)
        await runtime.broadcast({"type": "event", "event": ev.model_dump(mode="json")})

    async def _on_auth(challenge: AuthChallenge) -> AuthResolution:
        loop = asyncio.get_running_loop()
        runtime.status = JobStatus.PAUSED_AUTH
        runtime.pending_challenge = challenge
        runtime._auth_future = loop.create_future()
        await runtime.broadcast(
            {"type": "auth_challenge", "challenge": challenge.model_dump(mode="json")}
        )
        try:
            return await runtime._auth_future
        finally:
            runtime.pending_challenge = None
            if runtime._auth_future and not runtime._auth_future.done():
                runtime._auth_future.cancel()
            runtime._auth_future = None
            if runtime.status == JobStatus.PAUSED_AUTH:
                runtime.status = JobStatus.RUNNING

    async def _runner() -> None:
        runtime.status = JobStatus.RUNNING
        try:
            user_dir = settings.data_dir / "http_users" / hashlib.sha256(runtime.owner.encode()).hexdigest()
            user_settings = settings.model_copy(update={"data_dir": user_dir})
            agent = WebScrapingAgent(settings=user_settings, auth_callback=_on_auth, event_callback=_on_event)
            report = await agent.run(request, job_id=job_id)
            runtime.report = report
            runtime.status = report.status
            await runtime.broadcast({"type": "completed", "report": report.model_dump(mode="json")})
        except asyncio.CancelledError:
            runtime.status = JobStatus.FAILED
            await runtime.broadcast({"type": "failed", "error": "Job cancelled"})
            raise
        except Exception as exc:
            runtime.status = JobStatus.FAILED
            error = f"Job failed ({type(exc).__name__}); no report was published."
            event = JobEvent(event_type="failed", message=error)
            runtime.events.append(event)
            await runtime.broadcast({"type": "event", "event": event.model_dump(mode="json")})
            await runtime.broadcast({"type": "failed", "error": error})
        finally:
            if runtime._auth_future and not runtime._auth_future.done():
                runtime._auth_future.cancel()
            runtime._auth_future = None
            runtime.pending_challenge = None
            # Retain only the scrubbed request once credentials are no longer needed.
            runtime.request = request.model_copy(update={"auth": request.auth.model_copy(update={
                "password": None, "totp_secret": None, "extra_headers": {}})})

    task = asyncio.create_task(_runner())
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)
    return {"job_id": job_id, "status": runtime.status.value}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str, http_request: Request) -> Dict[str, Any]:
    runtime = owned_runtime(job_id, http_request.state.owner)
    return {
        "job_id": job_id,
        "status": runtime.status.value,
        "pending_challenge": runtime.pending_challenge.model_dump(mode="json")
        if runtime.pending_challenge
        else None,
        "events": [e.model_dump(mode="json") for e in runtime.events],
        "report": runtime.report.model_dump(mode="json") if runtime.report else None,
    }


@app.post("/api/jobs/{job_id}/auth/resume")
async def resume_auth(job_id: str, resolution: AuthResolution, http_request: Request) -> Dict[str, str]:
    runtime = owned_runtime(job_id, http_request.state.owner)
    if not runtime._auth_future or runtime._auth_future.done():
        raise HTTPException(status_code=400, detail="Job is not waiting for authentication")
    runtime._auth_future.set_result(resolution)
    return {"status": "resumed"}


@app.websocket("/ws/jobs/{job_id}")
async def job_ws(websocket: WebSocket, job_id: str) -> None:
    owner, error, _ = security.authenticate(websocket, settings)
    if error:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    runtime = JOBS.get(job_id)
    if not runtime or runtime.owner != owner:
        await websocket.send_json({"type": "error", "message": "Job not found"})
        await websocket.close()
        return

    q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
    runtime.subscribers.append(q)
    try:
        for ev in runtime.events:
            await websocket.send_json({"type": "event", "event": ev.model_dump(mode="json")})
        if runtime.pending_challenge:
            await websocket.send_json(
                {"type": "auth_challenge", "challenge": runtime.pending_challenge.model_dump(mode="json")}
            )
        if runtime.status in {JobStatus.FAILED, JobStatus.TIMEOUT} and not runtime.report:
            await websocket.send_json({"type": "failed", "status": runtime.status.value})
            return
        if runtime.report:
            await websocket.send_json({"type": "completed", "report": runtime.report.model_dump(mode="json")})
            return

        while True:
            msg = await q.get()
            await websocket.send_json(msg)
            if msg.get("type") in {"completed", "failed"}:
                break
    except WebSocketDisconnect:
        pass
    finally:
        if q in runtime.subscribers:
            runtime.subscribers.remove(q)
