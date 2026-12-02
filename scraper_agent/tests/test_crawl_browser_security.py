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
    return Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs', allowed_networks=['127.0.0.1/32'], origin_approval='ask', auto_resume_auth=False)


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
    payloads, resolutions = [], []
    async with async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            await page.add_init_script("""window.WebSocket = class {
              constructor() {
                window.__socket = this;
                setTimeout(() => this.emit({type:'auth_challenge',challenge:{challenge_type:'origin_approval',
                  reason:'Review APIs',url:'https://accounts.example.com:443',is_headful:true,origin_purpose:'api',
                  domain:'chosen',source_origin:'https://example.com:443',
                  requested_origins:['https://accounts.example.com:443','https://data.example.com:443']}}),30);
              }
              emit(data) { this.onmessage({data:JSON.stringify(data)}); }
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
                elif url.endswith('/auth/resume'):
                    resolutions.append(request.request.post_data_json)
                    if request.request.post_data_json['action'] == 'approve_origin':
                        await page.evaluate("window.__socket.emit({type:'auth_challenge',challenge:{challenge_type:'access_denied',reason:'Firebase project access denied',url:'https://console.firebase.google.com/project/test'}})")
                    else:
                        await page.evaluate("window.__socket.emit({type:'failed',error:'Simulated failure'})")
                    await request.fulfill(json={'status': 'resumed'})
                else:
                    await request.fulfill(body='', content_type='application/javascript')
            await page.route('**/*', route)
            await page.goto('http://127.0.0.1/workbench')
            await page.add_style_tag(content='.hidden {display:none} [hidden] {display:none}')
            await page.locator('#urls').fill('https://example.com/')
            await page.locator('#authOrigins').evaluate("el => el.value='https://accounts.example.com'")
            await page.locator('#crawlForm').evaluate('form => form.requestSubmit()')
            await page.locator('#approveOriginBtn').wait_for(state='visible')
            assert not await page.locator('#authPass').is_visible()
            assert 'https://data.example.com:443' in await page.locator('#authReason').inner_text()
            assert not await page.locator('#rememberOrigins').is_checked()
            await page.locator('#rememberOrigins').check()
            await page.locator('#approveOriginBtn').click()
            await page.wait_for_function("!document.getElementById('approveOriginBtn').disabled")
            assert await page.locator('#switchAccountBtn').is_visible()
            assert not await page.locator('#authPass').is_visible()
            await page.evaluate("window.__socket.emit({type:'auth_resumed'})")
            assert not await page.locator('#authPanel').is_visible()
            assert await page.locator('#statusText').inner_text() == 'RUNNING'
            await page.evaluate("window.__socket.emit({type:'auth_challenge',challenge:{challenge_type:'access_denied',reason:'Firebase project access denied'}})")
            await page.locator('#switchAccountBtn').click()
            await page.wait_for_function("!document.getElementById('switchAccountBtn').disabled")
            await page.wait_for_function("document.getElementById('statusText').textContent === 'FAILED'")
            assert payloads[0]['auth']['allowed_origins'] == ['https://accounts.example.com']
            assert resolutions[0]['action'] == 'approve_origin'
            assert resolutions[0]['remember_origins'] is True
            assert resolutions[1]['action'] == 'switch_account'
            assert 'remember_origins' not in resolutions[1]
            assert resolutions[0]['password'] is None
            assert 'Simulated failure' in await page.locator('#logs').inner_text()
            assert not await page.locator('#submitBtn').is_disabled()
            assert errors == []
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_redirect_error_names_blocked_origin_and_configuration(tmp_path, site):
    first, second, _ = site
    policy = NavigationPolicy([first], allowed_networks=['127.0.0.1/32'])
    browser = BrowserManager(CrawlParams(), policy=policy)
    try:
        await browser.start()
        page = await browser.new_page()
        with pytest.raises(PermissionError) as error:
            await browser.goto(page, first + '/redirect1')
        assert second in str(error.value)
        assert 'auth_allowed_origins' in str(error.value)
        assert 'ERR_BLOCKED_BY_CLIENT' not in str(error.value)
    finally:
        await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('preconfigured', [True, False])
async def test_approved_sso_redirect_reaches_login_challenge_and_resumes(tmp_path, monkeypatch, preconfigured):
    from analyst_agent.pipeline import TaskManagerAgent
    from analyst_agent.config.models import AnalysisMode, EmbeddedScrapeTaskConfig, PipelineTaskRequest
    from analyst_agent.config.settings import AnalystSettings
    from scraper_agent.config.models import AuthResolution

    class LoginSite(BaseHTTPRequestHandler):
        target = None
        sign_in = None
        def log_message(self, *args): pass
        def do_GET(self):
            if self.path == '/dashboard' and 'test_auth=ok' not in self.headers.get('Cookie', ''):
                self.send_response(302)
                self.send_header('Location', self.sign_in + '/signin')
                self.end_headers()
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            if self.path == '/signin':
                body = '<form method="POST" action="/signin"><input type="password" name="password"><button type="submit">Sign in</button></form>'
            else:
                body = '<html><title>Crash report</title><body><h1>Crash count: 2</h1></body></html>'
            self.wfile.write(body.encode())
        def do_POST(self):
            self.send_response(302)
            self.send_header('Set-Cookie', 'test_auth=ok; Path=/')
            self.send_header('Location', self.target + '/dashboard')
            self.end_headers()
    servers = [ThreadingHTTPServer(('127.0.0.1', 0), LoginSite) for _ in range(2)]
    LoginSite.target = f'http://127.0.0.1:{servers[0].server_port}'
    LoginSite.sign_in = f'http://127.0.0.1:{servers[1].server_port}'
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    from scraper_agent import agent as scraper_module
    native_agent = scraper_module.WebScrapingAgent
    active = []
    class CapturingBrowser(BrowserManager):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            active.append(self)
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', CapturingBrowser)
    def create_scraper(**kwargs):
        return native_agent(settings=settings_for(tmp_path), **kwargs)
    monkeypatch.setattr(scraper_module, 'WebScrapingAgent', create_scraper)
    challenges = []
    async def sign_in(challenge):
        challenges.append(challenge)
        if challenge.challenge_type == 'origin_approval':
            assert challenge.url == LoginSite.sign_in
            return AuthResolution(action='approve_origin')
        page = await active[-1].new_page()
        await page.locator('input[type=password]').fill('test-dummy-password')
        await page.locator('button[type=submit]').click()
        await page.wait_for_url(LoginSite.target + '/dashboard')
        return AuthResolution(action='interactive_done', save_session=False)
    try:
        manager = TaskManagerAgent(
            settings=AnalystSettings(_env_file=None, data_dir=tmp_path / 'analyst_state', output_dir=tmp_path / 'analyst_outputs'),
            scrape_auth_callback=sign_in,
        )
        result = await manager.run_task(PipelineTaskRequest(
            scrape_tasks=[EmbeddedScrapeTaskConfig(urls=[LoginSite.target + '/dashboard'],
                auth_allowed_origins=[LoginSite.sign_in] if preconfigured else [], auth_mode='auto', extract_mode='markdown_only',
                max_pages=1, use_cache=False)],
            mode=AnalysisMode.DETERMINISTIC_ONLY, skills=['executive_report'], enable_deep_rescrape=False,
        ))
        assert result.status == 'completed', result.errors
        assert len(challenges) == (1 if preconfigured else 2)
        assert challenges[-1].url == LoginSite.sign_in + '/signin'
        assert 'Crash count: 2' in result.analysis_report.enriched_items[0]['markdown']
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


@pytest.mark.asyncio
@pytest.mark.parametrize('action', ['approve_origin', 'abort', 'interactive_done'])
async def test_origin_requires_explicit_approval_and_is_scoped_to_job(tmp_path, site, action):
    from scraper_agent.config.models import AuthResolution
    first, second, received = site
    challenges = []
    async def approve(challenge):
        challenges.append(challenge)
        assert challenge.challenge_type == 'origin_approval'
        assert challenge.url == second
        assert not any(path == '/private_target' for path, _, _ in received)
        return AuthResolution(action=action)
    agent = WebScrapingAgent(settings=settings_for(tmp_path), auth_callback=approve)
    report = await agent.run(crawl(first + '/redirect1', auth=AuthConfig(mode=AuthMode.AUTO)))
    assert len(challenges) == 1
    allowed = action == 'approve_origin'
    assert report.status == (JobStatus.COMPLETED if allowed else JobStatus.FAILED)
    assert any(path == '/private_target' for path, _, _ in received) == allowed
    if allowed:
        assert not any('unapproved origin' in message for message in report.warnings)
        assert any('User approved sign-in origin' in message for message in report.auth_events)
        received.clear()
        # Approval was job-local, and auth=none never asks for approval.
        retry = await agent.run(crawl(first + '/redirect1'))
        assert retry.status == JobStatus.FAILED
        assert len(challenges) == 1
        assert not any(path == '/private_target' for path, _, _ in received)


@pytest.mark.asyncio
@pytest.mark.parametrize('repairable', [True, False])
async def test_model_schema_is_checked_before_live_page_extraction(tmp_path, site, monkeypatch, repairable):
    from types import SimpleNamespace
    from scraper_agent.extractor.llm_extractor import LLMExtractor
    from scraper_agent.extractor.validation import check_output_schema
    first, _, _ = site
    settings = settings_for(tmp_path)
    llm = LLMExtractor(settings=settings)
    outputs = [
        {'items': [{'field': 'title', 'type': 'string'}, {'field': 'url', 'type': 'string'}]}
        if repairable else {'items': [{'field': 'title', 'type': 'not-a-json-schema-type'}]},
        {'items': [{'title': 'PUBLIC_RECORD', 'url': first + '/'}]},
    ]
    async def complete(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(outputs.pop(0))))])
    monkeypatch.setattr(llm, '_acompletion_with_retry', complete)
    events = []
    async def emit(event): events.append(event)
    report = await WebScrapingAgent(settings=settings, llm_extractor=llm, event_callback=emit).run(crawl(
        first + '/', extraction=ExtractionConfig(mode=ExtractionMode.AUTO),
    ))
    assert not outputs
    assert report.status == (JobStatus.COMPLETED if repairable else JobStatus.PARTIAL), report.errors
    assert report.items[0]['title'] == 'PUBLIC_RECORD'
    assert report.pages[0].extraction_method == 'llm'
    if repairable:
        check_output_schema(report.resolved_schema)
        assert 'title' in report.resolved_schema['properties']['items']['items']['properties']
        assert any(event.event_type == 'warning' and 'converted' in event.message for event in events)
    else:
        assert report.resolved_schema is None
        assert any(event.event_type == 'warning' and 'Continuing without an inferred schema' in event.message for event in events)


@pytest.mark.asyncio
@pytest.mark.parametrize('granted', [True, False])
async def test_firebase_permission_wall_can_switch_account_without_publishing_error_text(tmp_path, monkeypatch, granted):
    from scraper_agent.config.models import AuthResolution
    target = 'https://console.firebase.google.com/project/test/crashlytics/app/ios:test'
    denial = 'The project does not exist or you do not have permission to list apps in the project'
    settings = settings_for(tmp_path)
    vault = SessionVault(settings)
    previous = {'cookies': [{'name': 'account', 'value': 'wrong_dummy_account',
        'domain': 'console.firebase.google.com', 'path': '/', 'secure': True, 'sameSite': 'Lax'}], 'origins': []}
    vault.save_storage_state('chosen', previous)
    browsers, starts, challenges = [], [], []
    class MockFirebaseBrowser(BrowserManager):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            browsers.append(self)
        async def start(self, **kwargs):
            starts.append(dict(kwargs))
            # Exercise the visible-browser transition without opening a GUI in the test.
            kwargs['headless_override'] = True
            context = await super().start(**kwargs)
            async def firebase_route(route):
                cookies = route.request.headers.get('cookie', '')
                if 'wrong_dummy_account' in cookies or ('authorized_dummy_account' in cookies and not granted):
                    body = f'<h1>{denial}</h1><p>Try switching accounts or go back to the homepage</p>'
                elif 'authorized_dummy_account' in cookies:
                    body = '<h1>Crash count: 2</h1>'
                else:
                    body = '''<form><input type="password"><button id="signin" type="button" onclick="document.cookie='account=authorized_dummy_account; path=/; secure';location.reload()">Sign in</button></form>'''
                await route.fulfill(body='<html><body>' + body + '</body></html>', content_type='text/html')
            await context.route('https://console.firebase.google.com/**', firebase_route)
            return context
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', MockFirebaseBrowser)
    async def validate_virtual_destination(policy, url, top_level=True):
        # All Firebase responses are fulfilled above; no live DNS or provider requests.
        policy.check_origin(url, top_level)
    monkeypatch.setattr(NavigationPolicy, 'validate', validate_virtual_destination)
    async def resolve(challenge):
        challenges.append(challenge)
        assert vault.load_storage_state('chosen') == previous
        if challenge.challenge_type == 'access_denied':
            return AuthResolution(action='switch_account' if len(challenges) == 1 else 'abort')
        page = await browsers[-1].new_page()
        await page.locator('#signin').click()
        await page.locator('h1').wait_for()
        return AuthResolution(action='interactive_done')
    report = await WebScrapingAgent(settings=settings, auth_callback=resolve).run(crawl(
        target, auth=AuthConfig(mode='auto', profile_name='chosen', extra_headers={'Authorization': 'Bearer DUMMY_OLD_HEADER'}),
    ))
    assert challenges[0].challenge_type == 'access_denied'
    assert challenges[1].challenge_type == 'login_form'
    assert starts[1] == {'headless_override': False, 'extra_headers': {}, 'http_credentials': {}}
    if granted:
        assert report.status == JobStatus.COMPLETED, report.errors
        assert 'Crash count: 2' in report.items[0]['markdown']
        assert denial not in json.dumps(report.items)
        assert 'authorized_dummy_account' in json.dumps(vault.load_storage_state('chosen'))
        assert 'wrong_dummy_account' not in json.dumps(vault.load_storage_state('chosen'))
    else:
        assert report.status == JobStatus.FAILED
        assert not report.items
        assert challenges[-1].challenge_type == 'access_denied'
        assert vault.load_storage_state('chosen') == previous
