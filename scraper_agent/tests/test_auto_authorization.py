"""Default authorization automation across sites, with source-bound supplied secrets."""
import asyncio
import base64
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scraper_agent.agent import WebScrapingAgent
from scraper_agent.auth.detector import AuthDetectionResult
from scraper_agent.auth.hitl import AuthHandler
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.browser.manager import BrowserManager
from scraper_agent.browser.policy import NavigationPolicy
from scraper_agent.config.models import AuthConfig, AuthResolution, CrawlJobRequest, CrawlParams, ExtractionConfig, PaginationConfig
from scraper_agent.config.settings import Settings


@pytest.mark.asyncio
async def test_auto_origin_policy_still_blocks_private_and_non_http_destinations():
    policy = NavigationPolicy(['https://source.example.com'], auto_approve=True)
    await policy.validate('https://8.8.8.8/api', top_level=False)
    assert policy.credentials_allowed('https://8.8.8.8/api')
    assert not policy.extra_headers_allowed('https://8.8.8.8/api')
    for url in ('http://127.0.0.1', 'http://169.254.169.254', 'http://10.0.0.1', 'file:///etc/passwd'):
        with pytest.raises(PermissionError):
            await policy.validate(url)
    settings = Settings(_env_file=None)
    assert settings.origin_approval == 'auto' and settings.auto_resume_auth


@pytest.fixture
def site():
    class Site(BaseHTTPRequestHandler):
        first = ''
        second = ''
        requests = []
        def log_message(self, *args): pass
        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header('Access-Control-Allow-Origin', self.first)
            self.send_header('Access-Control-Allow-Credentials', 'true')
            self.send_header('Access-Control-Allow-Headers', 'Authorization,X-Api-Key')
            self.end_headers()
        def do_GET(self):
            self.requests.append((self.server.server_port, self.path, dict(self.headers)))
            if self.path in {'/redirect', '/redirect_basic', '/redirect_login'}:
                self.send_response(302)
                next_path = '/basic' if self.path == '/redirect_basic' else '/protected' if self.path == '/redirect_login' else '/finish'
                self.send_header('Location', self.second + next_path)
                self.end_headers()
                return
            if self.path == '/basic' and self.headers.get('Authorization') != 'Basic ' + base64.b64encode(b'demo_user:demo_password').decode():
                self.send_response(401)
                self.send_header('WWW-Authenticate', 'Basic realm="Local Test"')
                self.end_headers()
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Access-Control-Allow-Origin', self.first)
            self.send_header('Access-Control-Allow-Credentials', 'true')
            if self.path == '/app':
                self.send_header('Set-Cookie', 'browser_session=BROWSER_COOKIE_VALUE; Path=/')
            self.end_headers()
            if self.path == '/app':
                body = '''<body><div id="content">Loading</div><script>
                fetch('SECOND/api',{credentials:'include',headers:{Authorization:'Bearer APP_OAUTH_TOKEN','X-Api-Key':'JOB_API_SECRET'}})
                  .then(r=>r.text()).then(text=>document.getElementById('content').innerHTML='<h1 id="ready">'+text+'</h1>');
                </script></body>'''.replace('SECOND', self.second)
            elif self.path == '/protected' and 'auth=ok' not in self.headers.get('Cookie', ''):
                body = '<form method="POST" action="/session"><input name="username"><input type="password" name="password"><button type="submit">Login</button></form>'
            elif self.path == '/api':
                body = 'Authorized data Events: 3'
            else:
                body = '<h1>Authorized data</h1><p>Events: 3</p>'
            self.wfile.write(body.encode())
        def do_POST(self):
            self.rfile.read(int(self.headers.get('Content-Length', '0')))
            self.send_response(302)
            self.send_header('Set-Cookie', 'auth=ok; Path=/')
            self.send_header('Location', '/protected')
            self.end_headers()
    servers = [ThreadingHTTPServer(('127.0.0.1', 0), Site) for _ in range(2)]
    Site.first = f'http://127.0.0.1:{servers[0].server_port}'
    Site.second = f'http://127.0.0.1:{servers[1].server_port}'
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield Site
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


def settings_for(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out', allowed_networks=['127.0.0.1/32'])


def request(url, auth=None, **params):
    return CrawlJobRequest(urls=[url], auth=auth or AuthConfig(mode='auto'),
        params=CrawlParams(max_pages=1, capture_screenshots=False, use_cache=False, total_timeout_s=25, **params),
        extraction=ExtractionConfig(mode='markdown_only'), pagination=PaginationConfig(mode='none'))


@pytest.mark.asyncio
@pytest.mark.parametrize('path', ['/app', '/redirect'])
async def test_auto_cross_origin_browsing_preserves_app_oauth_but_not_job_secrets(tmp_path, site, path):
    callback = AsyncMock(side_effect=AssertionError('Automatic origins must not need confirmation'))
    report = await WebScrapingAgent(settings=settings_for(tmp_path), auth_callback=callback).run(request(
        site.first + path, AuthConfig(extra_headers={'Authorization': 'Bearer JOB_BEARER_SECRET',
            'X-Api-Key': 'JOB_API_SECRET', 'Cookie': 'job_secret=JOB_COOKIE_SECRET'}),
        wait_for_selector='#ready' if path == '/app' else None,
    ))
    assert report.status.value == 'completed', report.errors
    assert 'Authorized data' in report.items[0]['markdown']
    callback.assert_not_awaited()
    source = next(headers for port, resource, headers in site.requests if resource == path)
    assert source['Authorization'] == 'Bearer JOB_BEARER_SECRET'
    targets = [headers for port, resource, headers in site.requests if port == int(site.second.rsplit(':', 1)[1]) and resource != '/favicon.ico']
    assert targets
    for headers in targets:
        assert headers.get('Authorization') == ('Bearer APP_OAUTH_TOKEN' if path == '/app' else None)
        assert 'X-Api-Key' not in headers
        assert 'JOB_COOKIE_SECRET' not in headers.get('Cookie', '')
    if path == '/app':
        assert 'browser_session=BROWSER_COOKIE_VALUE' in targets[0].get('Cookie', '')


@pytest.mark.asyncio
@pytest.mark.parametrize('path', ['/basic', '/protected'])
async def test_configured_basic_or_form_credentials_work_without_confirmation(tmp_path, site, path):
    callback = AsyncMock(side_effect=AssertionError('Configured credentials must be tried automatically'))
    report = await WebScrapingAgent(settings=settings_for(tmp_path), auth_callback=callback).run(request(
        site.first + path, AuthConfig(mode='auto', username='demo_user', password='demo_password'),
    ))
    assert report.status.value == 'completed', report.errors
    assert 'Authorized data' in report.items[0]['markdown']
    callback.assert_not_awaited()


@pytest.mark.asyncio
async def test_basic_credentials_are_not_retried_at_a_redirected_origin(tmp_path, site):
    report = await WebScrapingAgent(settings=settings_for(tmp_path)).run(request(
        site.first + '/redirect_basic', AuthConfig(username='demo_user', password='demo_password')))
    assert report.status.value == 'failed'
    target_port = int(site.second.rsplit(':', 1)[1])
    target_requests = [headers for port, resource, headers in site.requests if port == target_port and resource == '/basic']
    assert target_requests
    assert all('Authorization' not in headers for headers in target_requests)


@pytest.mark.asyncio
async def test_form_password_is_not_automatically_filled_at_an_unknown_origin(tmp_path, site, monkeypatch):
    browsers = []
    class HeadlessForTests(BrowserManager):
        async def start(self, **kwargs):
            kwargs['headless_override'] = True
            result = await super().start(**kwargs)
            browsers.append(self)
            return result
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', HeadlessForTests)
    async def decline(challenge):
        page = await browsers[-1].new_page()
        assert await page.locator('input[name=username]').input_value() == ''
        assert await page.locator('input[type=password]').input_value() == ''
        return AuthResolution(action='abort')
    callback = AsyncMock(side_effect=decline)
    report = await WebScrapingAgent(settings=settings_for(tmp_path), auth_callback=callback).run(request(
        site.first + '/redirect_login', AuthConfig(username='demo_user', password='demo_password')))
    assert report.status.value == 'failed'
    callback.assert_awaited_once()


@pytest.mark.asyncio
async def test_interactive_login_is_opened_and_resumed_without_a_done_action(tmp_path, site, monkeypatch):
    browsers, opened, challenges = [], [], []
    cancelled = asyncio.Event()
    class VirtualVisibleBrowser(BrowserManager):
        logical_headless = True
        @property
        def is_headless(self): return self.logical_headless
        async def start(self, **kwargs):
            if kwargs.get('headless_override') is False:
                self.logical_headless = False
                opened.append(True)
            kwargs['headless_override'] = True  # CI simulates a visible browser without a GUI.
            result = await super().start(**kwargs)
            browsers.append(self)
            return result
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', VirtualVisibleBrowser)
    async def user_signs_in_but_never_clicks_done(challenge):
        challenges.append(challenge)
        assert challenge.is_headful
        try:
            page = await browsers[-1].new_page()
            await page.locator('input[name=username]').fill('demo_user')
            await page.locator('input[type=password]').fill('demo_password')
            await page.locator('button[type=submit]').click()
            await asyncio.get_running_loop().create_future()
        finally:
            cancelled.set()
    settings = settings_for(tmp_path)
    for _ in range(2):
        report = await WebScrapingAgent(settings=settings, auth_callback=user_signs_in_but_never_clicks_done).run(request(site.first + '/protected'))
        assert report.status.value == 'completed', report.errors
        assert 'Authorized data' in report.items[0]['markdown']
    assert len(challenges) == 1 and len(opened) == 1
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_explicit_abort_wins_over_auto_resume(tmp_path):
    handler = AuthHandler(SessionVault(settings_for(tmp_path)), SecretRedactor(), AsyncMock(return_value=AuthResolution(action='abort')))
    handler._finalize_and_save = AsyncMock()
    page = SimpleNamespace(url='https://example.com/protected')
    result, _ = await handler.handle_challenge(page, SimpleNamespace(), AuthDetectionResult(True, 'login_form', 'sign in'),
        AuthConfig(), initial_url=page.url, is_headful=True)
    assert not result
    handler._finalize_and_save.assert_not_awaited()
