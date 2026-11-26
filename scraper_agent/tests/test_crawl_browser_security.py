"""Real Chromium regressions against local servers; no provider API is called."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from pydantic import ValidationError

from scraper_agent.agent import WebScrapingAgent
from scraper_agent.auth.vault import SessionVault
from scraper_agent.browser.manager import BrowserManager
from scraper_agent.browser.policy import NavigationPolicy
from scraper_agent.config.models import AuthConfig, AuthMode, CrawlJobRequest, CrawlParams, ExtractionConfig, ExtractionMode, JobStatus, PaginationConfig, PaginationMode
from scraper_agent.config.settings import Settings


@pytest.fixture
def site():
    class Handler(BaseHTTPRequestHandler):
        second = None
        received = []
        def log_message(self, *args): pass
        def do_GET(self):
            self.received.append((self.path, self.headers.get('Authorization'), self.headers.get('Cookie')))
            if self.path == '/redirect1':
                self.send_response(302)
                self.send_header('Location', '/redirect2')
                self.end_headers()
                return
            if self.path == '/redirect2':
                self.send_response(302)
                self.send_header('Location', self.second + '/private_target')
                self.end_headers()
                return
            if self.path == '/canonical_redirect':
                self.send_response(302)
                self.send_header('Location', '/canonical')
                self.end_headers()
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            body = '<html><body><h1>PUBLIC_RECORD</h1>'
            if self.path == '/image':
                body += '<img src="' + self.second + '/capture">'
            body += '</body></html>'
            self.wfile.write(body.encode())
    servers = [ThreadingHTTPServer(('127.0.0.1', 0), Handler) for _ in range(2)]
    Handler.second = f'http://127.0.0.1:{servers[1].server_port}'
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f'http://127.0.0.1:{servers[0].server_port}', Handler.second, Handler.received
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


def settings_for(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs', allowed_networks=['127.0.0.1/32'])


def crawl(url, **changes):
    values = dict(urls=[url], auth=AuthConfig(mode=AuthMode.NONE),
                  params=CrawlParams(max_pages=1, capture_screenshots=False, delay_between_pages_s=0, total_timeout_s=15),
                  pagination=PaginationConfig(mode=PaginationMode.NONE), extraction=ExtractionConfig(mode=ExtractionMode.MARKDOWN_ONLY))
    values.update(changes)
    return CrawlJobRequest(**values)


@pytest.mark.asyncio
async def test_each_redirect_hop_is_guarded_before_target_access(tmp_path, site):
    first, second, received = site
    report = await WebScrapingAgent(settings=settings_for(tmp_path)).run(crawl(first + '/redirect1'))
    assert report.status == JobStatus.FAILED
    assert not report.items
    assert not any(path == '/private_target' for path, _, _ in received)
    assert any('unapproved origin' in message for message in report.warnings)


@pytest.mark.asyncio
async def test_extra_credentials_are_not_sent_to_unapproved_resource_origins(tmp_path, site):
    first, second, received = site
    report = await WebScrapingAgent(settings=settings_for(tmp_path)).run(crawl(
        first + '/image', auth=AuthConfig(mode=AuthMode.NONE,
            extra_headers={'Authorization': 'Bearer DUMMY_SECRET_TOKEN', 'Cookie': 'sid=DUMMY_COOKIE_VALUE'})))
    assert report.status == JobStatus.COMPLETED
    main = next(row for row in received if row[0] == '/image')
    image = next(row for row in received if row[0] == '/capture')
    assert main[1] == 'Bearer DUMMY_SECRET_TOKEN'
    assert image[1:] == (None, None)


@pytest.mark.asyncio
async def test_storage_state_restores_and_context_never_reuses_legacy_directory(tmp_path, site):
    first, _, _ = site
    legacy = tmp_path / 'state' / 'browser_profiles' / 'alice'
    storage = {'cookies': [], 'origins': [{'origin': first, 'localStorage': [{'name': 'token', 'value': 'DUMMY_SAVED_TOKEN'}]}]}
    policy = NavigationPolicy([first], allowed_networks=['127.0.0.1/32'])
    browser = BrowserManager(CrawlParams(), user_data_dir=legacy, policy=policy)
    try:
        await browser.start(storage_state=storage)
        page = await browser.new_page()
        await browser.goto(page, first)
        assert await page.evaluate("localStorage.getItem('token')") == 'DUMMY_SAVED_TOKEN'
        await page.evaluate("localStorage.setItem('token','DUMMY_CHANGED_TOKEN')")
    finally:
        await browser.close()
    assert not legacy.exists()
    vault = SessionVault(settings_for(tmp_path))
    vault.save_storage_state('alice', storage)
    assert vault.delete_profile('alice')
    browser = BrowserManager(CrawlParams(), user_data_dir=legacy, policy=policy)
    try:
        await browser.start()
        page = await browser.new_page()
        await browser.goto(page, first)
        assert await page.evaluate("localStorage.getItem('token')") is None
    finally:
        await browser.close()
    assert not legacy.exists()


@pytest.mark.asyncio
async def test_public_cache_preserves_redirect_provenance(tmp_path, site):
    first, _, _ = site
    agent = WebScrapingAgent(settings=settings_for(tmp_path))
    live = await agent.run(crawl(first + '/canonical_redirect'))
    cached = await agent.run(crawl(first + '/canonical_redirect'))
    assert live.status == cached.status == JobStatus.COMPLETED
    assert live.items[0]['_meta']['source_url'] == cached.items[0]['_meta']['source_url'] == first + '/canonical'
    assert cached.telemetry.cache_hits == 1


@pytest.mark.asyncio
async def test_file_navigation_is_blocked_even_with_a_live_browser(tmp_path, site):
    first, _, _ = site
    secret = tmp_path / 'dummy_private.txt'
    secret.write_text('DUMMY_PRIVATE_FILE_CONTENT')
    browser = BrowserManager(CrawlParams(), policy=NavigationPolicy([first], allowed_networks=['127.0.0.1/32']))
    try:
        await browser.start()
        page = await browser.new_page()
        with pytest.raises(PermissionError):
            await browser.goto(page, secret.as_uri())
        assert page.url == 'about:blank'
    finally:
        await browser.close()


@pytest.mark.asyncio
async def test_workbench_handles_failed_jobs_and_sends_trusted_origins(tmp_path):
    from playwright.async_api import async_playwright
    html = (Path(__file__).parents[1] / 'scraper_agent' / 'web' / 'index.html').read_text()
    payloads = []
    async with async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            await page.add_init_script("""window.WebSocket = class {
              constructor() { setTimeout(() => this.onmessage?.({data:JSON.stringify({type:'failed',error:'Simulated failure'})}),30); }
            };""")
            async def route(request):
                url = request.request.url
                if url == 'http://127.0.0.1/workbench':
                    await request.fulfill(body=html, content_type='text/html')
                elif url.endswith('/api/config/defaults'):
                    await request.fulfill(json={'has_llm_key': False, 'default_extract_mode': 'markdown_only', 'available_models': [], 'default_model': ''})
                elif url.endswith('/api/jobs'):
                    payloads.append(request.request.post_data_json)
                    await request.fulfill(json={'job_id': 'ui_test', 'status': 'pending'})
                else:
                    await request.fulfill(body='', content_type='application/javascript')
            await page.route('**/*', route)
            await page.goto('http://127.0.0.1/workbench')
            await page.locator('#urls').fill('https://example.com/')
            await page.locator('#authOrigins').evaluate("el => el.value='https://accounts.example.com'")
            await page.locator('#crawlForm').evaluate('form => form.requestSubmit()')
            await page.wait_for_function("document.getElementById('statusText').textContent === 'FAILED'")
            assert payloads[0]['auth']['allowed_origins'] == ['https://accounts.example.com']
            assert 'Simulated failure' in await page.locator('#logs').inner_text()
            assert not await page.locator('#submitBtn').is_disabled()
            assert errors == []
        finally:
            await browser.close()
