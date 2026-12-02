from __future__ import annotations

import asyncio
import json
import webbrowser
from typing import List, Optional

import typer
import uvicorn
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

from scraper_agent.agent import WebScrapingAgent
from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.models import (
    AuthChallenge,
    AuthConfig,
    AuthMode,
    AuthResolution,
    CrawlJobRequest,
    CrawlParams,
    ExtractionConfig,
    ExtractionMode,
    JobEvent,
    PaginationConfig,
    PaginationMode,
)
from scraper_agent.config.settings import get_settings
from scraper_agent.tools import get_agent_tool_schemas

app = typer.Typer(
    name="scraper-agent",
    help="AI Web Browser Scraping Agent (CLI Wizard, Headless/HITL Auth, Web UI, Agent Tools)",
    no_args_is_help=True,
)
console = Console()


async def _cli_auth_callback(challenge: AuthChallenge) -> AuthResolution:
    if challenge.challenge_type == "origin_approval":
        requested = challenge.requested_origins or [challenge.url]
        console.print(("Authenticated APIs need your approval:\n" if challenge.origin_purpose == 'api' else "A redirect needs your approval:\n") + '\n'.join(requested), markup=False)
        approved = Confirm.ask("Trust these exact origins for this job and retry?", default=False)
        remember = approved and Confirm.ask(f"Remember for profile '{challenge.domain}' on {challenge.source_origin}?", default=False)
        return AuthResolution(action="approve_origin" if approved else "abort", remember_origins=remember)
    if challenge.challenge_type == "access_denied":
        console.print(challenge.reason, markup=False)
        action = Prompt.ask("Choose switch_account, retry after permissions update, or abort",
                            choices=["switch_account", "retry", "abort"], default="abort")
        return AuthResolution(action="interactive_done" if action == "retry" else action)
    if challenge.is_headful:
        if get_settings().auto_resume_auth:
            console.print('[cyan]Complete sign-in/2FA in the browser. Scraping resumes automatically; Ctrl+C stops the job.[/cyan]')
            return await asyncio.get_running_loop().create_future()
        console.print(
            "[cyan]Browser window is open. Complete login/CAPTCHA there, then press ENTER here...[/cyan]"
        )
        input()
        save = Confirm.ask("Save encrypted session for future runs?", default=True)
        return AuthResolution(action="interactive_done", save_session=save)

    console.print(
        Panel(
            f"[bold yellow]Authentication Required ({challenge.challenge_type})[/bold yellow]\n"
            f"URL: {challenge.url}\n"
            f"Reason: {challenge.reason}\n"
            f"Saved profile exists: {'Yes' if challenge.has_saved_profile else 'No'}\n\n"
            "[bold]Resolution Options:[/bold]\n"
            "  • [cyan]interactive[/cyan] : Open browser window for manual sign-in (recommended for Google/SSO/2FA/CAPTCHA)\n"
            "  • [cyan]credentials[/cyan] : Enter Username/Email & Password in terminal\n"
            "  • [cyan]use_profile[/cyan] : Retry using saved encrypted session\n"
            "  • [cyan]skip[/cyan] / [cyan]abort[/cyan]: Skip auth or abort job",
            title="HITL Auth Challenge",
            border_style="yellow",
        )
    )
    choices = ["interactive", "credentials", "skip", "abort"]
    if challenge.has_saved_profile:
        choices.insert(0, "use_profile")

    raw_choice = Prompt.ask(
        f"Choose resolution [{'/'.join(choices)}] (or enter Email directly to use credentials)",
        default=choices[0],
    ).strip()

    prefilled_username: Optional[str] = None
    if "@" in raw_choice and raw_choice not in choices:
        action = "credentials"
        prefilled_username = raw_choice
    elif raw_choice in choices:
        action = raw_choice
    else:
        action = Prompt.ask("Choose resolution", choices=choices, default=choices[0])

    if action == "use_profile":
        return AuthResolution(action="use_profile")
    if action == "credentials":
        username = prefilled_username or Prompt.ask("Username / Email")
        password = Prompt.ask("Password", password=True)
        totp = Prompt.ask("TOTP 2FA Secret (leave blank if none)", default="")
        save = Confirm.ask("Save encrypted session for future runs?", default=True)
        return AuthResolution(
            action="credentials",
            username=username,
            password=password,
            totp_secret=totp or None,
            save_session=save,
        )
    if action == "interactive":
        return AuthResolution(action="request_interactive")
    if action == "skip":
        return AuthResolution(action="skip")
    return AuthResolution(action="abort")


def _print_report_summary(report) -> None:  # type: ignore[no-untyped-def]
    t = report.telemetry
    table = Table(title=f"Scraping Report: {report.job_id} ({report.status.value})")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Items Extracted", str(len(report.items)))
    table.add_row("Pages Succeeded / Requested", f"{t.pages_succeeded} / {t.pages_requested}")
    table.add_row("Duration", f"{t.total_duration_s:.2f}s (avg {t.avg_page_duration_s:.2f}s/page)")
    table.add_row("LLM / Det / Cache", f"{t.llm_calls} / {t.deterministic_hits} / {t.cache_hits}")
    table.add_row("Tokens (Prompt + Completion)", f"{t.total_tokens:,} ({t.prompt_tokens:,} + {t.completion_tokens:,})")
    table.add_row("Estimated Cost (USD)", f"${t.total_cost_usd:.6f}")
    table.add_row("Output Directory", str(report.output_dir or "-"))
    console.print(table)

    if report.exported_files:
        console.print("[bold]Exported Files:[/bold]")
        for fmt, path in report.exported_files.items():
            console.print(f"  - {fmt}: {path}")


def _run_with_graceful_shutdown(coro):  # type: ignore[no-untyped-def]
    """Run an async coroutine and give SSL/HTTP transports a moment to close before loop shutdown (Python 3.9)."""
    async def _runner():  # type: ignore[no-untyped-def]
        try:
            return await coro
        finally:
            await asyncio.sleep(0.25)

    return asyncio.run(_runner())


@app.command()
def wizard() -> None:
    """Interactive wizard to configure URL, authentication, crawl parameters, and run."""
    console.print(Panel("[bold cyan]AI Web Browser Scraping Agent Wizard[/bold cyan]", expand=False))

    urls: List[str] = []
    while not urls:
        raw_urls = Prompt.ask("Enter target URL(s) (comma-separated)")
        urls = [u.strip() for u in raw_urls.split(",") if u.strip()]
        if not urls:
            console.print("[red]Please enter at least 1 valid URL.[/red]")

    prompt = Prompt.ask(
        "What data do you want to extract? (Natural language prompt)",
        default="Extract main items, titles, summaries, and links",
    ).strip() or "Extract main items, titles, summaries, and links"

    # Crawl parameters (Quick defaults, with optional advanced configuration)
    max_pages = IntPrompt.ask("Max pages to crawl", default=3)
    configure_advanced = Confirm.ask(
        "Configure advanced options (limits, timeouts, pagination, auth, model)?",
        default=False,
    )

    cfg_settings = get_settings()
    default_mode = cfg_settings.resolve_default_extraction_mode()
    default_model = cfg_settings.resolve_default_model()

    max_items: Optional[int] = None
    total_timeout_s = 300
    page_timeout_ms = 30000
    delay_s = 1.0
    pag_mode = PaginationMode.AUTO
    url_pattern = None
    start_page = 1
    end_page = None
    page_numbers = None
    next_selector = None
    auth_mode = AuthMode.AUTO
    profile_name: Optional[str] = None
    auth_origin: List[str] = []
    headless = True
    wizard_extract_mode = ExtractionMode(default_mode)
    model: Optional[str] = default_model

    if configure_advanced:
        max_items_raw = Prompt.ask("Max items to extract (leave blank for unlimited)", default="")
        max_items = int(max_items_raw) if max_items_raw.strip() else None
        total_timeout_s = IntPrompt.ask("Total job timeout (seconds)", default=300)
        page_timeout_ms = IntPrompt.ask("Per-page timeout (ms)", default=30000)
        delay_s = float(Prompt.ask("Delay between pages (seconds)", default="1.0"))

        # Pagination
        pag_mode_str = Prompt.ask(
            "Pagination mode",
            choices=[m.value for m in PaginationMode],
            default=PaginationMode.AUTO.value,
        )
        pag_mode = PaginationMode(pag_mode_str)
        if pag_mode == PaginationMode.URL_PATTERN:
            url_pattern = Prompt.ask("URL pattern with {page} placeholder (e.g. https://site.com?page={page})")
            specific = Prompt.ask("Specific page numbers (e.g. 1,3,5) or leave blank for range", default="")
            if specific.strip():
                page_numbers = [int(x.strip()) for x in specific.split(",") if x.strip()]
            else:
                start_page = IntPrompt.ask("Start page", default=1)
                end_page = IntPrompt.ask("End page", default=start_page + max_pages - 1)
        elif pag_mode == PaginationMode.CLICK_SELECTOR:
            next_selector = Prompt.ask("CSS selector for Next button")

        # Auth
        auth_mode_str = Prompt.ask(
            "Authentication mode",
            choices=[m.value for m in AuthMode],
            default=AuthMode.AUTO.value,
        )
        auth_mode = AuthMode(auth_mode_str)
        profile_name_raw = Prompt.ask(
            "Auth profile name (leave blank for auto-domain; set unique name for multi-user)",
            default="",
        ).strip()
        profile_name = profile_name_raw or None
        trusted_origins = Prompt.ask("Additional trusted SSO origins (comma-separated, or blank)", default="")
        auth_origin = [value.strip() for value in trusted_origins.split(",") if value.strip()]

        headless = Confirm.ask("Run browser in headless mode?", default=(auth_mode != AuthMode.INTERACTIVE))
        extract_mode_str = Prompt.ask(
            "Extraction mode",
            choices=[m.value for m in ExtractionMode],
            default=default_mode,
        )
        wizard_extract_mode = ExtractionMode(extract_mode_str)
        if wizard_extract_mode in (ExtractionMode.AUTO, ExtractionMode.LLM) and default_model is not None:
            model = Prompt.ask("LLM Model (LiteLLM format)", default=default_model)
        elif wizard_extract_mode == ExtractionMode.LLM:
            model = Prompt.ask("LLM Model (LiteLLM format)", default="gemini/gemini-2.5-flash")
        else:
            model = None

    req = CrawlJobRequest(
        urls=urls,  # type: ignore[arg-type]
        auth=AuthConfig(mode=auth_mode, profile_name=profile_name, allowed_origins=auth_origin or []),
        pagination=PaginationConfig(
            mode=pag_mode,
            start_page=start_page,
            end_page=end_page,
            page_numbers=page_numbers,
            url_pattern=url_pattern,
            next_button_selector=next_selector,
        ),
        params=CrawlParams(
            max_pages=max_pages,
            max_items=max_items,
            total_timeout_s=total_timeout_s,
            page_timeout_ms=page_timeout_ms,
            delay_between_pages_s=delay_s,
            headless=headless,
        ),
        extraction=ExtractionConfig(
            mode=wizard_extract_mode,
            prompt=prompt,
            llm_model=model,
        ),
    )

    async def _on_event(ev: JobEvent) -> None:
        console.print(f"[dim]{ev.timestamp.strftime('%H:%M:%S')}[/dim] [{ev.event_type}] {ev.message}")

    agent = WebScrapingAgent(auth_callback=_cli_auth_callback, event_callback=_on_event)
    report = _run_with_graceful_shutdown(agent.run(req))
    _print_report_summary(report)


@app.command()
def run(
    url: List[str] = typer.Option(..., "--url", "-u", help="Target URL(s)"),
    prompt: str = typer.Option("Extract main content", "--prompt", "-p", help="Extraction prompt"),
    extract_mode: ExtractionMode = typer.Option(ExtractionMode.AUTO, "--extract-mode", help="auto | markdown_only | css | llm"),
    css_selectors_json: Optional[str] = typer.Option(None, "--css-selectors", help="JSON string of CSS selector spec"),
    max_pages: int = typer.Option(5, "--max-pages"),
    max_items: Optional[int] = typer.Option(None, "--max-items"),
    max_depth: int = typer.Option(1, "--max-depth"),
    total_timeout_s: int = typer.Option(300, "--timeout"),
    page_timeout_ms: int = typer.Option(30000, "--page-timeout-ms"),
    delay_between_pages_s: float = typer.Option(1.0, "--delay"),
    wait_until: str = typer.Option("domcontentloaded", "--wait-until"),
    wait_for_selector: Optional[str] = typer.Option(None, "--wait-for-selector"),
    pagination_mode: PaginationMode = typer.Option(PaginationMode.AUTO, "--pagination"),
    url_pattern: Optional[str] = typer.Option(None, "--url-pattern"),
    auth_mode: AuthMode = typer.Option(AuthMode.AUTO, "--auth"),
    profile_name: Optional[str] = typer.Option(None, "--profile-name"),
    auth_origin: Optional[List[str]] = typer.Option(None, "--auth-origin", help="Additional trusted origin for SSO/navigation; repeat as needed."),
    allow_empty: bool = typer.Option(False, "--allow-empty", help="Explicitly accept a successful page with no records."),
    headless: bool = typer.Option(True, "--headless/--headful"),
    use_cache: bool = typer.Option(True, "--use-cache/--no-cache"),
    proxy: Optional[str] = typer.Option(None, "--proxy"),
    model: Optional[str] = typer.Option(None, "--model", help="Model for the selected AI connection (uses its default if omitted)"),
    export_format: List[str] = typer.Option(["json", "markdown", "html"], "--export-format"),
    json_output: bool = typer.Option(False, "--json", help="Print JSON report to stdout (for agent/npx integration)"),
) -> None:
    """Non-interactive CLI execution (ideal for scripts, npx wrappers, and external AI agents)."""
    req = CrawlJobRequest(
        urls=url,  # type: ignore[arg-type]
        auth=AuthConfig(mode=auth_mode, profile_name=profile_name, allowed_origins=auth_origin or []),
        pagination=PaginationConfig(mode=pagination_mode, url_pattern=url_pattern),
        params=CrawlParams(
            max_pages=max_pages,
            max_items=max_items,
            max_depth=max_depth,
            total_timeout_s=total_timeout_s,
            page_timeout_ms=page_timeout_ms,
            delay_between_pages_s=delay_between_pages_s,
            wait_until=wait_until,  # type: ignore[arg-type]
            wait_for_selector=wait_for_selector,
            headless=headless,
            use_cache=use_cache,
            proxy=proxy,
        ),
        extraction=ExtractionConfig(
            mode=extract_mode,
            prompt=prompt,
            css_selectors=json.loads(css_selectors_json) if css_selectors_json else None,
            llm_model=model,
            allow_empty=allow_empty,
        ),
        export_formats=export_format,  # type: ignore[arg-type]
    )

    async def _on_event(ev: JobEvent) -> None:
        if not json_output:
            console.print(f"[dim]{ev.timestamp.strftime('%H:%M:%S')}[/dim] [{ev.event_type}] {ev.message}")

    agent = WebScrapingAgent(
        auth_callback=None if json_output else _cli_auth_callback,
        event_callback=_on_event,
    )
    report = _run_with_graceful_shutdown(agent.run(req))
    if json_output:
        print(json.dumps(report.model_dump(mode="json"), ensure_ascii=False))
    else:
        _print_report_summary(report)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
    open_browser: bool = typer.Option(False, "--open/--no-open", help="Open the workbench in your browser after startup."),
) -> None:
    """Start the FastAPI Web UI & REST/WebSocket server."""
    from scraper_agent.http_security import loopback
    settings = get_settings()
    if host != "localhost" and not loopback(host) and not (settings.api_token or settings.api_tokens):
        raise typer.BadParameter("Configure SCRAPER_API_TOKEN or SCRAPER_API_TOKENS before binding remotely.")
    console.print(f"[bold green]Starting Scraper Agent Web UI at http://{host}:{port}[/bold green]")
    if open_browser:
        browser_host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        if ":" in browser_host:
            browser_host = f"[{browser_host}]"
        browser_url = f"http://{browser_host}:{port}"

        class BrowserOpeningServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    try:
                        await asyncio.to_thread(webbrowser.open, browser_url)
                    except Exception:
                        console.print(f"[yellow]Could not open the browser. Open {browser_url} manually.[/yellow]")

        config = uvicorn.Config("scraper_agent.api:app", host=host, port=port, reload=False)
        BrowserOpeningServer(config).run()
        return
    uvicorn.run("scraper_agent.api:app", host=host, port=port, reload=False)


@app.command()
def profiles() -> None:
    """List saved encrypted authentication profiles."""
    vault = SessionVault()
    items = vault.list_profiles()
    if not items:
        console.print("[yellow]No saved profiles found.[/yellow]")
        return
    for name in items:
        console.print(f"- {name}")


@app.command("clear-cache")
def clear_cache(
    pages: bool = typer.Option(True, "--pages/--no-pages", help="Clear cached page HTML/Markdown"),
    selectors: bool = typer.Option(True, "--selectors/--no-selectors", help="Clear learned CSS selectors"),
) -> None:
    """Clear SQLite crawl cache (page HTML/Markdown and learned CSS selectors)."""
    from scraper_agent.crawler.cache import CrawlCache

    res = CrawlCache().clear(pages=pages, selectors=selectors)
    console.print(
        f"[green]Cleared cache:[/green] {res['pages']} page(s), {res['selectors']} selector(s)."
    )


@app.command("clear-profile")
def clear_profile(
    name: Optional[str] = typer.Argument(None, help="Profile name or domain to delete"),
    all_profiles: bool = typer.Option(False, "--all", help="Delete all saved authentication profiles"),
) -> None:
    """Delete saved encrypted authentication profile(s) (logout / reset session)."""
    vault = SessionVault()
    if all_profiles:
        count = vault.clear_all_profiles()
        console.print(f"[green]Deleted {count} saved profile(s).[/green]")
        return
    if not name:
        console.print("[red]Provide a profile name or pass --all.[/red]")
        raise typer.Exit(code=1)
    if vault.delete_profile(name):
        console.print(f"[green]Deleted profile:[/green] {name}")
    else:
        console.print(f"[yellow]Profile not found:[/yellow] {name}")


@app.command()
def models() -> None:
    """List models available through the selected AI connection."""
    settings = get_settings()
    available = asyncio.run(settings.fetch_live_models())
    if not available:
        console.print("[yellow]No AI connection configured. Open AI Connection in the workbench or configure a local/API provider.[/yellow]")
        return
    console.print("[bold cyan]Available AI models:[/bold cyan]")
    for model in available:
        console.print(f"  - {model}")


@app.command("tool-schema")
def tool_schema() -> None:
    """Print OpenAI/Gemini/MCP-compatible JSON tool schema."""
    print(json.dumps(get_agent_tool_schemas(), indent=2, ensure_ascii=False))


@app.command()
def mcp() -> None:
    """Start the MCP (Model Context Protocol) JSON-RPC stdio server."""
    from scraper_agent.mcp_server import main as mcp_main

    mcp_main()


@app.command("doctor")
def doctor() -> None:
    """Check local environment readiness (Python, Chromium, AI connection, storage, and port)."""
    import platform
    import socket
    import sys

    from agent_ai.codex import find_codex
    from agent_ai.config import read_preference
    from agent_ai.gemini import find_gemini

    settings = get_settings()
    table = Table(title="Scraper Agent Environment Doctor")
    table.add_column("Check", style="cyan")
    table.add_column("Status")
    table.add_column("Details", style="dim")

    py_ok = sys.version_info >= (3, 9)
    table.add_row("Python >= 3.9", "[green]OK[/green]" if py_ok else "[red]FAIL[/red]", f"{platform.python_version()} ({sys.executable})")

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exe = p.chromium.executable_path
        from pathlib import Path
        chrome_ok = bool(exe and Path(exe).exists())
        table.add_row("Playwright Chromium", "[green]OK[/green]" if chrome_ok else "[red]MISSING[/red]", str(exe if chrome_ok else "Run: playwright install chromium"))
    except Exception as exc:
        table.add_row("Playwright Chromium", "[red]MISSING[/red]", f"Run: playwright install chromium ({exc})")

    conn = read_preference()
    default_model = settings.resolve_default_model()
    if default_model:
        table.add_row("Primary AI", "[green]OK[/green]", f"{conn.provider} / {default_model}")
    else:
        table.add_row("Primary AI", "[yellow]0-KEY MODE[/yellow]", "Markdown/CSS mode active. Open AI Connection in Web UI or set .env keys for LLM.")

    codex_bin = find_codex()
    table.add_row("Codex CLI", "[green]FOUND[/green]" if codex_bin else "[yellow]NOT FOUND[/yellow]", str(codex_bin or "Optional: needed for ChatGPT account sign-in"))

    google_bin = find_gemini()
    table.add_row("Antigravity CLI", "[green]FOUND[/green]" if google_bin else "[yellow]NOT FOUND[/yellow]", str(google_bin or "Optional: run agent_ai/scripts/install_google_runtime.py for Gemini"))

    port_busy = False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        port_busy = sock.connect_ex(("127.0.0.1", 8000)) == 0
    table.add_row("Port 8000", "[yellow]IN USE[/yellow]" if port_busy else "[green]FREE[/green]", "http://127.0.0.1:8000")
    table.add_row("Output Directory", "[green]OK[/green]", str(settings.output_dir.resolve()))
    console.print(table)


if __name__ == "__main__":
    app()
