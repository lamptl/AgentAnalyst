from __future__ import annotations

import asyncio
import json
import webbrowser
from pathlib import Path
from typing import List, Optional

import typer
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.config.models import (
    AnalysisGoalType,
    AnalysisMode,
    AnalysisReport,
    AnalysisRequest,
    AnalystJobEvent,
    PipelineTaskRequest,
)
from analyst_agent.config.settings import get_analyst_settings
from analyst_agent.mcp_server import main as run_mcp_stdio
from analyst_agent.pipeline import TaskManagerAgent
from analyst_agent.skills_engine.registry import SkillRegistry
from analyst_agent.tools import get_analyst_tool_schemas

app = typer.Typer(
    name="analyst-agent",
    help="Autonomous 5-Stage Closed-Loop Data Analyst & Multi-Skill Processing Agent (CLI, Web UI, MCP, Skills)",
    no_args_is_help=True,
)
console = Console()


def _print_summary(report: AnalysisReport) -> None:
    b = report.buffer_summary
    v = report.verification
    table = Table(title=f"Analysis Report: {report.analysis_id} ({report.status})")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Effective Mode", f"{report.effective_mode} (model: {report.llm_model or '0-token-deterministic'})")
    table.add_row("Records (Unique / Raw / Dups)", f"{b.unique_items_count} / {b.raw_items_count} / {b.duplicates_removed}")
    table.add_row("Source Domains", ", ".join(f"{d} ({c})" for d, c in b.domains_distribution.items()) or "-")
    table.add_row("Reference Project", report.reference_project.name if report.reference_project else "None (Standalone)")
    table.add_row("Skills Executed", ", ".join(report.selected_skills) or "-")
    table.add_row("Trends / Gaps / Action Items", f"{len(report.trends)} / {len(report.gap_matrix)} / {len(report.action_items)}")
    table.add_row(
        "Integrity Checks & Citations",
        f"{v.score}/100 ({'PASSED' if v.passed else 'WARN'}) — {v.valid_citations_count}/{v.total_citations_checked} citations verified",
    )
    table.add_row("Self-Healing Rounds Used", str(report.self_healing_rounds_used))
    table.add_row("Tokens / Cost (USD)", f"{report.total_tokens:,} / ${report.total_cost_usd:.6f}")
    table.add_row("Output Directory", str(report.output_dir or "-"))
    console.print(table)

    console.print(f"[dim]Verification scope: {v.scope}[/dim]")
    for warning in report.warnings:
        console.print(f"[yellow]Warning: {warning}[/yellow]")
    console.print(Panel(report.executive_summary, title="Executive Summary", border_style="blue"))

    if report.exported_files:
        console.print("[bold]Exported Deliverables & Skill Artifacts:[/bold]")
        for fmt, path in report.exported_files.items():
            console.print(f"  - [cyan]{fmt}[/cyan]: {path}")


def _resolve_latest_scrape_source() -> Optional[str]:
    settings = get_analyst_settings()
    candidates = [
        settings.scraper_output_dir.expanduser(),
        Path(__file__).resolve().parents[2] / "scraper_agent" / "outputs",
    ]
    for base in candidates:
        if not base.exists() or not base.is_dir():
            continue
        dirs = [
            sub
            for sub in base.iterdir()
            if sub.is_dir() and (sub / "data.json").exists()
        ]
        if dirs:
            latest = max(dirs, key=lambda d: (d / "data.json").stat().st_mtime)
            return str((latest / "data.json").resolve())
    return None


@app.command()
def run(
    source: Optional[List[str]] = typer.Option(
        None,
        "--source",
        "-s",
        help="Path(s) to data.json/CSV/job folder. If omitted, automatically picks the latest job in scraper_agent/outputs!",
    ),
    config_file: Optional[Path] = typer.Option(
        None,
        "--config",
        "-c",
        help="Optional path to a JSON task config file (AnalysisRequest) for single-command execution.",
    ),
    goal: Optional[str] = typer.Option(
        None,
        "--goal",
        "-g",
        help="Analysis objective (defaults to ANALYST_DEFAULT_GOAL in .env).",
    ),
    skills: Optional[str] = typer.Option(
        None,
        "--skills",
        "-k",
        help="Comma-separated skill IDs or 'all' (defaults to ANALYST_DEFAULT_SKILLS in .env).",
    ),
    goal_type: AnalysisGoalType = typer.Option(
        AnalysisGoalType.COMPREHENSIVE,
        "--goal-type",
        help="Analysis focus type.",
    ),
    mode: AnalysisMode = typer.Option(
        AnalysisMode.AUTO,
        "--mode",
        "-m",
        help="Execution mode: auto, llm, or deterministic_only (no LLM calls).",
    ),
    ref_project: Optional[str] = typer.Option(
        None,
        "--ref-project",
        "-r",
        help="Reference Project path (defaults to ANALYST_DEFAULT_REF_PROJECT in .env).",
    ),
    ref_desc: Optional[str] = typer.Option(
        None,
        "--ref-desc",
        help="Optional inline description of the Reference Project.",
    ),
    model: Optional[str] = typer.Option(
        None,
        "--model",
        help="LiteLLM model identifier (e.g. gemini/gemini-2.5-flash).",
    ),
    scenario_metric: Optional[str] = typer.Option(None, "--scenario-metric", help="Explicit numeric field for descriptive scenario bounds; not a prediction."),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Output machine-readable JSON to stdout (for AI agents & npx wrappers).",
    ),
) -> None:
    """
    Run the 5-stage multi-skill analysis pipeline.
    Can be run with 0 flags (`analyst-agent run`) using defaults from .env and the latest scraper_agent output!
    """
    cfg_settings = get_analyst_settings()
    registry = SkillRegistry(cfg_settings)

    if config_file and config_file.exists():
        raw_cfg = json.loads(config_file.read_text(encoding="utf-8"))
        req = AnalysisRequest(**raw_cfg)
    else:
        resolved_sources = list(source or [])
        if not resolved_sources:
            auto_src = _resolve_latest_scrape_source()
            if not auto_src:
                console.print(
                    "[red]No --source provided and no existing job found in scraper_agent/outputs. "
                    "Pass --source <path> or use `analyst-agent pipeline --url <url>`.[/red]"
                )
                raise typer.Exit(code=1)
            if not json_output:
                console.print(f"[cyan]Auto-selected latest scrape output:[/cyan] {auto_src}")
            resolved_sources = [auto_src]

        raw_skills = skills or cfg_settings.default_skills
        if raw_skills.strip().lower() == "all":
            skill_list = [s.skill_id for s in registry.list_all()]
        else:
            skill_list = [x.strip() for x in raw_skills.split(",") if x.strip()]

        req = AnalysisRequest(
            data_sources=resolved_sources,
            goal=goal or cfg_settings.default_goal,
            goal_type=goal_type,
            skills=skill_list,
            mode=mode,
            reference_project_path=ref_project or cfg_settings.default_ref_project,
            reference_project_description=ref_desc,
            llm_model=model,
            scenario_metric=scenario_metric,
        )

    async def _on_ev(ev: AnalystJobEvent) -> None:
        if not json_output:
            ts = ev.timestamp.strftime("%H:%M:%S")
            pct = f" {ev.progress_pct}%" if ev.progress_pct is not None else ""
            console.print(f"[dim]{ts}{pct}[/dim] [[cyan]{ev.stage}[/cyan]] {ev.message}")

    agent = DataAnalystAgent(settings=cfg_settings, event_callback=_on_ev)
    report = asyncio.run(agent.run(req))
    if json_output:
        print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2))
    else:
        _print_summary(report)


@app.command("wizard")
def wizard() -> None:
    """Interactive single-command wizard to configure input source, skills, reference project, and run."""
    console.print(Panel("[bold cyan]AI Data Analyst & Multi-Skill Processing Wizard[/bold cyan]", expand=False))
    cfg_settings = get_analyst_settings()
    registry = SkillRegistry(cfg_settings)

    input_choice = Prompt.ask(
        "Choose input source mode",
        choices=["latest_scrape", "file_path", "scrape_new_url"],
        default="latest_scrape" if _resolve_latest_scrape_source() else "scrape_new_url",
    )

    urls: List[str] = []
    sources: List[str] = []
    if input_choice == "latest_scrape":
        auto_src = _resolve_latest_scrape_source()
        if auto_src:
            console.print(f"[green]Selected latest scrape job:[/green] {auto_src}")
            sources = [auto_src]
        else:
            raw_p = Prompt.ask("No scrape job found. Enter path to data.json/CSV")
            sources = [raw_p.strip()]
    elif input_choice == "file_path":
        raw_p = Prompt.ask("Enter path(s) to data.json, .csv, .jsonl, or job folder (comma-separated)")
        sources = [x.strip() for x in raw_p.split(",") if x.strip()]
    else:
        raw_u = Prompt.ask("Enter target URL(s) to scrape first (comma-separated)")
        urls = [x.strip() for x in raw_u.split(",") if x.strip()]

    all_ids = [s.skill_id for s in registry.list_all()]
    console.print(f"[dim]Available Skills ({len(all_ids)}): {', '.join(all_ids)}[/dim]")
    raw_skills = Prompt.ask(
        "Skills to execute (comma-separated, or 'all')",
        default=cfg_settings.default_skills,
    )
    skill_list = all_ids if raw_skills.strip().lower() == "all" else [x.strip() for x in raw_skills.split(",") if x.strip()]

    goal = Prompt.ask("Analysis objective", default=cfg_settings.default_goal)
    ref_proj = Prompt.ask(
        "Reference Project path for Gap Analysis (leave blank for standalone)",
        default=cfg_settings.default_ref_project or "",
    ).strip() or None

    selected_model: Optional[str] = None
    available_models = asyncio.run(cfg_settings.fetch_live_models())
    if available_models:
        default_m = cfg_settings.resolve_default_model() or available_models[0]
        console.print("[bold cyan]Available LLM Models from API Key:[/bold cyan]")
        for i, m in enumerate(available_models, start=1):
            console.print(f"  [cyan]{i}.[/cyan] {m}{' [green](Default)[/green]' if m == default_m else ''}")
        choice_raw = Prompt.ask(
            "Select LLM Model (enter number 1..N or model name)",
            default=default_m,
        ).strip()
        if choice_raw.isdigit() and 1 <= int(choice_raw) <= len(available_models):
            selected_model = available_models[int(choice_raw) - 1]
        else:
            selected_model = choice_raw or default_m

    async def _on_ev(ev: AnalystJobEvent) -> None:
        ts = ev.timestamp.strftime("%H:%M:%S")
        pct = f" {ev.progress_pct}%" if ev.progress_pct is not None else ""
        console.print(f"[dim]{ts}{pct}[/dim] [[cyan]{ev.stage}[/cyan]] {ev.message}")

    manager = TaskManagerAgent(settings=cfg_settings, event_callback=_on_ev)
    p_req = PipelineTaskRequest(
        urls=urls,
        existing_data_sources=sources,
        goal=goal,
        skills=skill_list,
        reference_project_path=ref_proj,
        llm_model=selected_model,
    )
    res = asyncio.run(manager.run_task(p_req))
    if res.analysis_report:
        _print_summary(res.analysis_report)


@app.command("pipeline")
def run_full_pipeline(
    url: Optional[List[str]] = typer.Option(
        None,
        "--url",
        "-u",
        help="Target URL(s) to scrape automatically via scraper_agent before analysis.",
    ),
    source: Optional[List[str]] = typer.Option(
        None,
        "--source",
        "-s",
        help="Optional existing data.json path(s) or job folder(s) to include.",
    ),
    goal: str = typer.Option(
        "Analyze key trends, extract actionable insights, and propose concrete improvements.",
        "--goal",
        "-g",
        help="End-to-end task objective.",
    ),
    skills: Optional[str] = typer.Option(
        "executive_report,trend_analysis,chart_power,project_improver",
        "--skills",
        "-k",
        help="Comma-separated skill IDs to execute on the dataset (or 'all' for all built-in and custom skills).",
    ),
    extract_prompt: Optional[str] = typer.Option(
        None,
        "--extract-prompt",
        help="Custom scraping extraction prompt (auto-derived from --goal if omitted).",
    ),
    goal_type: AnalysisGoalType = typer.Option(
        AnalysisGoalType.COMPREHENSIVE,
        "--goal-type",
    ),
    mode: AnalysisMode = typer.Option(
        AnalysisMode.AUTO,
        "--mode",
        "-m",
    ),
    max_pages: int = typer.Option(5, "--max-pages"),
    max_items: Optional[int] = typer.Option(None, "--max-items"),
    ref_project: Optional[str] = typer.Option(
        None,
        "--ref-project",
        "-r",
        help="Optional reference project path for gap analysis and a prioritized improvement backlog.",
    ),
    ref_desc: Optional[str] = typer.Option(None, "--ref-desc"),
    model: Optional[str] = typer.Option(None, "--model"),
    scenario_metric: Optional[str] = typer.Option(None, "--scenario-metric", help="Explicit numeric field for descriptive scenario bounds."),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    """
    End-to-End Task Manager: takes target URL(s) and/or existing data + goal + skills,
    manages all 6 steps (Scrape -> Buffer -> Coordinator -> Multi-Skill Specialists -> Verifier -> Final Report).
    """
    registry = SkillRegistry()
    if skills and skills.strip().lower() == "all":
        skill_list = [s.skill_id for s in registry.list_all()]
    else:
        skill_list = [x.strip() for x in (skills or "").split(",") if x.strip()]

    req = PipelineTaskRequest(
        urls=url or [],
        existing_data_sources=source or [],
        goal=goal,
        extraction_prompt=extract_prompt,
        goal_type=goal_type,
        skills=skill_list,
        mode=mode,
        max_pages=max_pages,
        max_items=max_items,
        reference_project_path=ref_project,
        reference_project_description=ref_desc,
        llm_model=model,
        scenario_metric=scenario_metric,
    )

    async def _on_ev(ev: AnalystJobEvent) -> None:
        if not json_output:
            ts = ev.timestamp.strftime("%H:%M:%S")
            console.print(f"[dim]{ts}[/dim] [[cyan]{ev.stage}[/cyan]] {ev.message}")

    manager = TaskManagerAgent(event_callback=_on_ev)
    result = asyncio.run(manager.run_task(req))

    if json_output:
        print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return

    step_table = Table(title=f"End-to-End Task Pipeline: {result.task_id} ({result.status})")
    step_table.add_column("Step", style="cyan")
    step_table.add_column("Status", style="green")
    step_table.add_column("Duration", style="magenta")
    step_table.add_column("Summary")
    for st in result.steps:
        step_table.add_row(st.title, st.status.value, f"{st.duration_s:.2f}s", st.summary)
    console.print(step_table)

    if result.analysis_report:
        _print_summary(result.analysis_report)
    if result.manifest_path:
        console.print(f"[bold cyan]Task Manifest:[/bold cyan] {result.manifest_path}")


@app.command("skills")
def list_skills_cmd() -> None:
    """List available built-in and custom data processing skills."""
    registry = SkillRegistry()
    table = Table(title="Available Data Processing Skills (--skills)")
    table.add_column("Skill ID", style="cyan")
    table.add_column("Name", style="green")
    table.add_column("Category", style="magenta")
    table.add_column("HTML Artifact", style="yellow")
    table.add_column("Description")
    for s in registry.list_all():
        table.add_row(
            s.skill_id,
            s.name,
            s.category,
            "Yes" if s.produces_html_artifact else "No",
            s.description,
        )
    console.print(table)


@app.command("list-scrape-jobs")
def list_scrape_jobs(
    scraper_outputs: Optional[Path] = typer.Option(
        None,
        "--dir",
        help="Directory containing scraper_agent job folders.",
    ),
) -> None:
    """List available scraper_agent job outputs ready for analysis."""
    settings = get_analyst_settings()
    target_dir = (scraper_outputs or settings.scraper_output_dir).expanduser()
    if not target_dir.exists():
        console.print(f"[yellow]Directory not found: {target_dir}[/yellow]")
        return

    table = Table(title=f"Available Scrape Jobs in {target_dir}")
    table.add_column("Job ID", style="cyan")
    table.add_column("data.json Path", style="green")
    for sub in sorted(target_dir.iterdir()):
        data_json = sub / "data.json"
        if sub.is_dir() and data_json.exists():
            table.add_row(sub.name, str(data_json))
    console.print(table)


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host"),
    port: Optional[int] = typer.Option(None, "--port", "-p", help="Bind port (defaults to ANALYST_PORT=8001 in .env)"),
    open_browser: bool = typer.Option(True, "--open/--no-open", help="Automatically open the Web UI in your browser"),
) -> None:
    """Launch the standalone Web UI Management Workbench & REST/WebSocket server."""
    cfg_settings = get_analyst_settings()
    from analyst_agent.http_security import loopback
    if host != "localhost" and not loopback(host) and not cfg_settings.api_token:
        raise typer.BadParameter("Set ANALYST_API_TOKEN before binding to a remote interface.")
    actual_port = port or cfg_settings.port
    url = f"http://{host}:{actual_port}"
    console.print(
        Panel(
            f"[bold cyan]AI Data Analyst & Multi-Skill Workbench[/bold cyan]\n"
            f"Web UI: [underline]{url}[/underline]\n"
            f"API Docs: [underline]{url}/docs[/underline]",
            expand=False,
        )
    )
    if open_browser:
        browser_host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        if ":" in browser_host:
            browser_host = f"[{browser_host}]"
        browser_url = f"http://{browser_host}:{actual_port}"

        class BrowserOpeningServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    try:
                        await asyncio.to_thread(webbrowser.open, browser_url)
                    except Exception:
                        console.print(f"[yellow]Could not open the browser. Open {browser_url} manually.[/yellow]")

        config = uvicorn.Config("analyst_agent.api:app", host=host, port=actual_port, reload=False)
        BrowserOpeningServer(config).run()
        return
    uvicorn.run("analyst_agent.api:app", host=host, port=actual_port, reload=False)


@app.command("doctor")
def doctor_cmd() -> None:
    """Check local environment readiness (Python, AI connection, embedded scraper, paths, and port)."""
    import platform
    import socket
    import sys

    from agent_ai.codex import find_codex
    from agent_ai.config import read_preference
    from agent_ai.gemini import find_gemini

    cfg_settings = get_analyst_settings()
    table = Table(title="Analyst Agent Environment Doctor")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Details", style="dim")

    py_ok = sys.version_info >= (3, 9)
    table.add_row("Python >= 3.9", "[green]OK[/green]" if py_ok else "[red]FAIL[/red]", f"{platform.python_version()} ({sys.executable})")

    conn = read_preference()
    default_model = cfg_settings.resolve_default_model()
    if default_model:
        table.add_row("Primary AI", "[green]OK[/green]", f"{conn.provider} / {default_model}")
    else:
        table.add_row("Primary AI", "[yellow]0-KEY MODE[/yellow]", "Deterministic mode active. Open AI Connection in Web UI or set .env keys for LLM.")

    codex_bin = find_codex()
    table.add_row("Codex CLI", "[green]FOUND[/green]" if codex_bin else "[yellow]NOT FOUND[/yellow]", str(codex_bin or "Optional: needed for ChatGPT sign-in & isolated_bugfix sandbox"))

    google_bin = find_gemini()
    table.add_row("Antigravity CLI", "[green]FOUND[/green]" if google_bin else "[yellow]NOT FOUND[/yellow]", str(google_bin or "Optional: run agent_ai/scripts/install_google_runtime.py for Gemini"))

    try:
        import scraper_agent  # noqa: F401
        table.add_row("Embedded Scraper", "[green]OK[/green]", "scraper_agent package importable")
    except Exception as exc:
        table.add_row("Embedded Scraper", "[yellow]MISSING[/yellow]", str(exc))

    port_busy = False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        port_busy = sock.connect_ex(("127.0.0.1", cfg_settings.port)) == 0
    table.add_row(f"Port {cfg_settings.port}", "[yellow]IN USE[/yellow]" if port_busy else "[green]FREE[/green]", f"http://127.0.0.1:{cfg_settings.port}")
    table.add_row("Output Directory", "[green]OK[/green]", str(cfg_settings.output_dir.resolve()))
    console.print(table)


@app.command("mcp")
def mcp_cmd() -> None:
    """Start the JSON-RPC 2.0 MCP Server over stdio for AI IDE/Chat integration."""
    run_mcp_stdio()


@app.command("models")
def list_models_cmd() -> None:
    """List models available through the selected AI connection."""
    cfg_settings = get_analyst_settings()
    models = asyncio.run(cfg_settings.fetch_live_models())
    default_m = cfg_settings.resolve_default_model()
    if not models:
        console.print("[yellow]No AI connection configured. Open AI Connection in the workbench or configure a local/API provider.[/yellow]")
        return
    table = Table(title=f"Available AI Models ({len(models)})")
    table.add_column("#", style="dim")
    table.add_column("Model ID", style="cyan")
    table.add_column("Default", style="green")
    for idx, m in enumerate(models, start=1):
        table.add_row(str(idx), m, "✓ Default" if m == default_m else "")
    console.print(table)


@app.command("tool-schema")
def tool_schema_cmd() -> None:
    """Print OpenAI/Gemini/MCP function tool schemas as JSON."""
    print(json.dumps(get_analyst_tool_schemas(), indent=2, ensure_ascii=False))


@app.command("repair-prepare")
def repair_prepare(
    source: List[str] = typer.Option(..., "--source", "-s"),
    project: str = typer.Option(..., "--project"),
    test_command: Optional[List[str]] = typer.Option(None, "--test-command"),
    max_groups: int = typer.Option(3, "--max-groups", min=1, max=20),
    goal: str = typer.Option("Investigate and repair the supplied bug groups, with regression tests and a reviewed patch.", "--goal"),
) -> None:
    """Prepare an isolated repair draft. Does not apply changes to the source project."""
    from analyst_agent.config.models import RemediationOptions
    report = asyncio.run(DataAnalystAgent().run(AnalysisRequest(
        data_sources=source, reference_project_path=project, goal=goal,
        skills=["isolated_bugfix"], mode=AnalysisMode.DETERMINISTIC_ONLY,
        remediation=RemediationOptions(test_commands=test_command or [], max_groups=max_groups),
    )))
    print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))


@app.command("repair-preview")
def repair_preview(draft_id: str = typer.Argument(...)) -> None:
    """Inspect a saved repair diff, its revision, and actual test results."""
    from analyst_agent.remediation import RepairDrafts
    print(json.dumps(RepairDrafts(get_analyst_settings()).preview(draft_id), indent=2, ensure_ascii=False))


@app.command("repair-apply")
def repair_apply(
    draft_id: str = typer.Argument(...),
    revision: str = typer.Option(..., "--revision"),
    confirm: bool = typer.Option(False, "--confirm", help="Explicitly apply the already reviewed revision to the source project."),
) -> None:
    """Apply a reviewed, passing repair draft as uncommitted source changes."""
    from analyst_agent.remediation import RepairDrafts
    try:
        result = RepairDrafts(get_analyst_settings()).apply(draft_id, revision, confirm)
    except (ValueError, OSError) as exc:
        console.print(str(exc), markup=False)
        raise typer.Exit(code=1) from exc
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    app()
