"""Real browsers and HTTP servers: scrape -> analyze -> export -> reopen.

All state and source projects live under pytest's temporary directory. External
CDNs are blocked so a missing chart library cannot hide broken report rendering.
"""
import asyncio
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
import uvicorn
from playwright.async_api import async_playwright


async def use_saved_source(page):
    await page.locator('[data-input-tab="paneScraperOut"]').click()
    await page.locator('#sourcePaths').evaluate('details => details.open = true')
    if not await page.locator('#goal').input_value():
        await page.locator('#goal').fill('Summarize these records and create a clear report.')


@pytest_asyncio.fixture
async def workbenches(tmp_path, monkeypatch):
    from agent_ai.config import ConnectionPreference, save_preference
    from scraper_agent import api as scraper
    from scraper_agent.config.settings import Settings
    from analyst_agent import api as analyst
    from analyst_agent.config.settings import AnalystSettings

    save_preference(ConnectionPreference(provider="none"))
    for key in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_API_BASE"):
        monkeypatch.delenv(key, raising=False)
    reference = tmp_path / "User's projects"
    reference.mkdir()
    (reference / "sample").mkdir()
    (reference / "README.md").write_text("Project notes")
    scraper_settings = Settings(_env_file=None, data_dir=tmp_path / "scraper-state",
        output_dir=tmp_path / "scrapes", allowed_networks=["127.0.0.0/8"])
    analyst_settings = AnalystSettings(_env_file=None, data_dir=tmp_path / "analyst-state",
        output_dir=tmp_path / "analyses", scraper_output_dir=scraper_settings.output_dir,
        allowed_reference_roots=[reference])
    servers, tasks, sockets, urls = [], [], [], []
    try:
        for module, settings in ((scraper, scraper_settings), (analyst, analyst_settings)):
            settings.ensure_dirs()
            monkeypatch.setattr(module, "settings", settings)
            monkeypatch.setattr(module, "JOBS", {})
            for route in module.app.routes:
                if getattr(route, "path", None) == "/outputs":
                    monkeypatch.setattr(route.app, "directory", str(settings.output_dir))
                    monkeypatch.setattr(route.app, "all_directories", [str(settings.output_dir)])
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            sockets.append(sock)
            urls.append(f"http://127.0.0.1:{sock.getsockname()[1]}")
            server = uvicorn.Server(uvicorn.Config(module.app, log_level="error", timeout_graceful_shutdown=2))
            servers.append(server)
            tasks.append(asyncio.create_task(server.serve(sockets=[sock])))
        for _ in range(200):
            if all(server.started for server in servers):
                break
            await asyncio.sleep(.02)
        assert all(server.started for server in servers)
        yield SimpleNamespace(scraper=scraper, analyst=analyst, urls=urls, reference=reference,
                              settings=analyst_settings, tmp=tmp_path)
    finally:
        for server in servers:
            server.should_exit = True
        try:
            await asyncio.wait_for(asyncio.gather(*tasks), 10)
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for sock in sockets:
                sock.close()


@pytest_asyncio.fixture
async def browser():
    async with async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            context = await browser.new_context()
            await context.route("https://**/*", lambda route: route.abort())
            yield context
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_scrape_analyze_export_and_reopen_after_restart(workbenches, browser):
    class Catalog(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b'<html><h1>Catalog</h1><div class="item"><b>A</b><span>10</span></div><div class="item"><b>B</b><span>20</span></div></html>')
    site = ThreadingHTTPServer(("127.0.0.1", 0), Catalog)
    thread = threading.Thread(target=site.serve_forever, daemon=True)
    thread.start()
    errors = []
    try:
        page = await browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(workbenches.urls[0])
        await page.wait_for_function("document.getElementById('llmModel').options.length > 0")
        await page.locator('#urls').fill(f'http://127.0.0.1:{site.server_port}/catalog')
        await page.locator('#scraperAdvanced').evaluate('details => details.open = true')
        await page.locator('[role=radio][data-value=css]').click()
        await page.locator('#cssSelectors').fill(json.dumps({'base_selector': '.item', 'fields': [
            {'name': 'name', 'selector': 'b', 'attribute': 'text'},
            {'name': 'price', 'selector': 'span', 'attribute': 'text'}]}))
        await page.locator('#maxPages').fill('1')
        async with page.expect_response(lambda res: res.url.endswith('/api/jobs') and res.request.method == 'POST') as started:
            await page.locator('#crawlForm').evaluate('form=>form.requestSubmit()')
        job_id = (await (await started.value).json())['job_id']
        await page.wait_for_function("document.getElementById('statusText').textContent === 'COMPLETED'", timeout=45000)
        state = workbenches.scraper.JOBS[job_id]
        assert len(state.report.items) == 2
        assert not await page.locator('#submitBtn').is_disabled()
        assert await page.locator('#downloadLinks a').count() == 4
        download = await page.request.get(workbenches.urls[0] + f'/outputs/{job_id}/data.json')
        assert download.status == 200
        assert len((await download.json())['items']) == 2
        await page.reload()
        await page.wait_for_function("document.getElementById('metricItems').textContent === '2'")

        analyst = await browser.new_page()
        analyst.on('pageerror', lambda error: errors.append(str(error)))
        await analyst.goto(workbenches.urls[1])
        await analyst.wait_for_function("document.getElementById('dataSources').value.length > 0")
        await use_saved_source(analyst)
        await analyst.locator('#analysisTools').evaluate('details => details.open = true')
        await analyst.locator('.skill-card').filter(has_text='Descriptive Scenario Bounds').click()
        await analyst.locator('#scenarioMetric').fill('price_num')
        await analyst.locator('#analysisAdvanced').evaluate('details => details.open = true')
        await analyst.locator('[role=radio][data-value=deterministic_only]').click()
        async with analyst.expect_response(lambda res: res.url.endswith('/api/jobs') and res.request.method == 'POST') as started:
            await analyst.locator('#analystForm').evaluate('form=>form.requestSubmit()')
        analysis_id = (await (await started.value).json())['job_id']
        await analyst.wait_for_function("['COMPLETED','COMPLETED_WITH_WARNINGS'].includes(document.getElementById('statusText').textContent)", timeout=45000)
        report = workbenches.analyst.JOBS[analysis_id].report
        assert report.analysis_id == analysis_id
        assert workbenches.analyst.JOBS[analysis_id].request.scenario_metric == 'price_num'
        assert report.buffer_summary.unique_items_count == 2
        assert report.skill_results
        assert await analyst.locator('#artifactLinksBar a').count() >= 3
        for url in report.exported_urls.values():
            assert (await analyst.request.get(workbenches.urls[1] + url)).status == 200
        # Reopen saved history with no in-memory runtime, as after a host restart.
        workbenches.analyst.JOBS.clear()
        await analyst.reload()
        await analyst.locator(f'#jobHistorySelect option[value="{analysis_id}"]').wait_for(state='attached')
        await analyst.locator('#jobHistorySelect').select_option(analysis_id)
        await analyst.wait_for_function("document.getElementById('kpiRecords').textContent === '2'")
        assert not await analyst.locator('#runBtn').is_disabled()
        assert errors == []
    finally:
        await asyncio.to_thread(site.shutdown)
        site.server_close()
        thread.join(timeout=2)


@pytest.mark.asyncio
async def test_reference_browser_upload_errors_and_invalid_request_recovery(workbenches, browser):
    page = await browser.new_page()
    errors, dialogs = [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    async def dismiss(dialog):
        dialogs.append(dialog.message)
        await dialog.dismiss()
    page.on('dialog', dismiss)
    await page.goto(workbenches.urls[1])
    await page.add_style_tag(content='.hidden{display:none}')
    await use_saved_source(page)
    await page.locator('#analysisAdvanced').evaluate('details => details.open = true')
    await page.locator('#browseRefProjectBtn').click()
    await page.wait_for_function("document.getElementById('fsCurrentPath').textContent.includes(\"User's projects\")")
    assert await page.locator('#fsEntriesList').get_by_text('[DIR] sample', exact=True).count() == 1
    assert await page.locator('#fsEntriesList').get_by_text('[FILE] README.md').count() == 0
    await page.locator('#fsEntriesList').get_by_text('[DIR] sample', exact=True).click()
    await page.wait_for_function("document.getElementById('fsCurrentPath').textContent.endsWith('/sample')")
    await page.locator('#fsSelectCurrentDirBtn').click()
    assert await page.locator('#refProjectPath').input_value() == str(workbenches.reference / 'sample')
    await page.locator('#browserFileInput').set_input_files({'name':'bad.exe', 'mimeType':'text/plain', 'buffer':b'not data'})
    await page.wait_for_function("document.getElementById('browserFileInput').value === ''")
    assert dialogs and 'Unsupported upload type' in dialogs[-1]
    await page.locator('#browserFileInput').set_input_files({'name':'sample.json', 'mimeType':'application/json', 'buffer':b'[{"name":"Uploaded","price":5}]'})
    await page.wait_for_function("document.getElementById('dataSources').value.includes('sample.json')")
    await page.locator('#dataSources').fill('/outside-allowed-roots/missing.json')
    await page.locator('#analystForm').evaluate('form=>form.requestSubmit()')
    await page.wait_for_function("document.getElementById('statusText').textContent === 'FAILED'")
    assert not await page.locator('#runBtn').is_disabled()
    assert errors == []


@pytest.mark.asyncio
@pytest.mark.parametrize('which', ['scraper', 'analyst'])
@pytest.mark.parametrize('drop_stream', [False, True])
async def test_stop_task_releases_resources_and_stream_subscribers(workbenches, browser, monkeypatch, which, drop_stream):
    module = getattr(workbenches, which)
    started, released = asyncio.Event(), asyncio.Event()
    class WaitingWorker:
        def __init__(self, **kwargs):
            pass
        async def run(self, request, job_id=None):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                released.set()
        async def run_task(self, request, task_id=None):
            return await self.run(request)
    monkeypatch.setattr(module, 'WebScrapingAgent' if which == 'scraper' else 'TaskManagerAgent', WaitingWorker)
    page = await browser.new_page()
    if drop_stream:
        await page.route_web_socket('**/ws/jobs/*', lambda ws: ws.close())
    await page.goto(workbenches.urls[0 if which == 'scraper' else 1])
    if which == 'scraper':
        await page.locator('#urls').fill('https://example.com/')
        form, run = 'crawlForm', 'submitBtn'
    else:
        upload = await page.request.post(workbenches.urls[1] + '/api/sources/upload', data={'filename':'data.json','content':'[{"name":"x"}]'})
        await use_saved_source(page)
        await page.locator('#dataSources').fill((await upload.json())['saved_path'])
        form, run = 'analystForm', 'runBtn'
    await page.locator('#' + form).evaluate('form=>form.requestSubmit()')
    await asyncio.wait_for(started.wait(), 5)
    await page.locator('#stopJobBtn').wait_for(state='visible')
    assert await page.locator('#' + run).is_disabled()
    runtime = next(iter(module.JOBS.values()))
    # Refresh while the worker is idle: the previous WebSocket must release its
    # queue subscriber even though there are no new job events to wake it.
    if not drop_stream:
        await page.reload()
        if which == 'analyst':
            await page.locator(f'#jobHistorySelect option[value="{runtime.job_id}"]').wait_for(state='attached')
            await page.locator('#jobHistorySelect').select_option(runtime.job_id)
    await page.locator('#stopJobBtn').wait_for(state='visible')
    for _ in range(100):
        if len(runtime.subscribers) <= 1:
            break
        await asyncio.sleep(.02)
    assert len(runtime.subscribers) <= 1
    if drop_stream:
        # No terminal WebSocket event reaches the page. HTTP polling must still
        # discover cancellation and restore the form's controls.
        response = await page.request.post(workbenches.urls[0 if which == 'scraper' else 1] + f'/api/jobs/{runtime.job_id}/cancel')
        assert response.status == 200
    else:
        await page.locator('#stopJobBtn').click()
    await page.wait_for_function("document.getElementById('statusText').textContent === 'CANCELLED'")
    assert released.is_set()
    assert not await page.locator('#' + run).is_disabled()
    assert not await page.locator('#stopJobBtn').is_visible()
    for _ in range(100):
        if not runtime.subscribers:
            break
        await asyncio.sleep(.02)
    assert runtime.subscribers == []
    assert runtime.task.done()


@pytest.mark.asyncio
@pytest.mark.parametrize('which', ['scraper', 'analyst'])
async def test_failed_network_submission_can_be_retried(workbenches, browser, which):
    page = await browser.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await page.goto(workbenches.urls[0 if which == 'scraper' else 1])
    form, field, run, value = ('crawlForm', 'urls', 'submitBtn', 'https://example.com') if which == 'scraper' else ('analystForm', 'dataSources', 'runBtn', '/tmp/sample.json')
    if which == 'analyst': await use_saved_source(page)
    await page.locator('#' + field).fill(value)
    async def offline(route):
        if route.request.method == 'POST':
            await route.abort()
        else:
            await route.continue_()
    await page.route('**/api/jobs', offline)
    await page.locator('#' + form).evaluate('form=>form.requestSubmit()')
    await page.wait_for_function("document.getElementById('statusText').textContent === 'FAILED'")
    assert not await page.locator('#' + run).is_disabled()
    assert await page.locator('#' + field).input_value() == value
    assert errors == []


@pytest.mark.asyncio
async def test_late_defaults_do_not_override_the_users_extraction_choice(workbenches, browser):
    page = await browser.new_page()
    release = asyncio.Event()
    async def delayed(route):
        await release.wait()
        await route.continue_()
    await page.route('**/api/config/defaults', delayed)
    try:
        await page.goto(workbenches.urls[0])
        await page.locator('#scraperAdvanced').evaluate('details => details.open = true')
        await page.locator('[role=radio][data-value=css]').click()
        release.set()
        await page.wait_for_function("!document.getElementById('llmModel').textContent.includes('Loading AI connection')")
        assert await page.locator('[role=radio][data-value=css]').get_attribute('aria-checked') == 'true'
        assert await page.locator('#cssBox').is_visible()
    finally:
        release.set()


@pytest.mark.asyncio
async def test_first_project_can_be_added_from_the_browser_without_restart(workbenches, browser):
    workbenches.settings.allowed_reference_roots = []
    page = await browser.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await page.goto(workbenches.urls[1])
    await page.add_style_tag(content='.hidden{display:none}')
    await page.locator('#analysisAdvanced').evaluate('details => details.open = true')
    await page.locator('#browseRefProjectBtn').click()
    await page.get_by_text('No reference projects added yet.', exact=False).wait_for()
    await page.locator('#fsProjectPath').fill(str(workbenches.reference / 'missing'))
    await page.locator('#fsAllowProjectBtn').click()
    await page.wait_for_function("document.getElementById('fsProjectGrantStatus').textContent.includes('not found')")
    assert not await page.locator('#fsAllowProjectBtn').is_disabled()
    await page.locator('#fsProjectPath').fill(str(workbenches.reference))
    await page.locator('#fsAllowProjectBtn').click()
    await page.wait_for_function("document.getElementById('refProjectPath').value.includes(\"User's projects\")")
    assert not await page.locator('#fsBrowserModal').is_visible()
    await page.reload()
    await page.locator('#analysisAdvanced').evaluate('details => details.open = true')
    await page.locator('#browseRefProjectBtn').click()
    await page.wait_for_function("document.getElementById('fsCurrentPath').textContent.includes(\"User's projects\")")
    assert await page.locator('#fsEntriesList').get_by_text('[DIR] sample', exact=True).count() == 1
    assert errors == []
