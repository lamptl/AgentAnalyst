"""Session reuse across modes, server restarts and isolated browser identities."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from cryptography.fernet import Fernet

from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.settings import Settings
from scraper_agent.http_security import COOKIE_NAME, WorkbenchSecurity


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs')


def connection(cookie='', local=True):
    return SimpleNamespace(url=SimpleNamespace(hostname='127.0.0.1', scheme='http'),
        headers={'host': '127.0.0.1'}, cookies={COOKIE_NAME: cookie},
        client=SimpleNamespace(host='127.0.0.1' if local else '192.0.2.1'))


def test_workbench_identity_survives_restart_and_stays_isolated(settings):
    owner, error, cookie = WorkbenchSecurity().authenticate(connection(), settings, bootstrap=True)
    assert owner and not error and cookie
    assert WorkbenchSecurity().authenticate(connection(cookie), settings)[:2] == (owner, None)
    other_owner, _, _ = WorkbenchSecurity().authenticate(connection(), settings, bootstrap=True)
    assert other_owner != owner
    replacement = cookie[:-4] + 'AAAA'
    assert WorkbenchSecurity().authenticate(connection(replacement), settings)[0] is None
    assert WorkbenchSecurity().authenticate(connection(cookie, local=False), settings)[0] is None


def test_expired_local_session_renews_same_identity_only_at_bootstrap(settings, monkeypatch):
    from scraper_agent import http_security
    owner, _, cookie = WorkbenchSecurity().authenticate(connection(), settings, bootstrap=True)
    original_time = http_security.time.time
    monkeypatch.setattr(http_security.time, 'time', lambda: original_time() + 13 * 3600)
    assert WorkbenchSecurity().authenticate(connection(cookie), settings)[0] is None
    renewed_owner, error, renewed = WorkbenchSecurity().authenticate(connection(cookie), settings, bootstrap=True)
    assert renewed_owner == owner and not error and renewed and renewed != cookie
    assert WorkbenchSecurity().authenticate(connection(renewed), settings)[0] == owner


def test_workbench_identity_rejects_changed_key_or_token(settings):
    from pydantic import SecretStr
    owner, _, cookie = WorkbenchSecurity().authenticate(connection(), settings, bootstrap=True)
    rotated = settings.model_copy(update={'vault_key': Fernet.generate_key().decode()})
    assert WorkbenchSecurity().authenticate(connection(cookie), rotated)[0] is None
    settings.api_token = SecretStr('FIRST_DUMMY_API_TOKEN')
    request = connection()
    request.headers['authorization'] = 'Bearer FIRST_DUMMY_API_TOKEN'
    security = WorkbenchSecurity()
    owner, _, cookie = security.authenticate(request, settings, bootstrap=True)
    settings.api_token = SecretStr('SECOND_DUMMY_API_TOKEN')
    assert security.authenticate(connection(cookie), settings)[0] is None
    assert WorkbenchSecurity().authenticate(connection(cookie), settings)[0] is None


def test_indexeddb_tokens_are_registered_for_redaction():
    redactor = SecretRedactor()
    redactor.add_storage_state({'origins': [{'indexedDB': [{'name': 'firebaseLocalStorageDb', 'stores': [{
        'name': 'firebaseLocalStorage', 'records': [{'value': {'stsTokenManager': {
            'accessToken': 'DUMMY_INDEXEDDB_ACCESS_TOKEN', 'refreshToken': 'DUMMY_INDEXEDDB_REFRESH_TOKEN',
        }}}],
    }]}]}]})
    assert redactor.redact('DUMMY_INDEXEDDB_ACCESS_TOKEN') == '<REDACTED>'
    assert redactor.redact('DUMMY_INDEXEDDB_REFRESH_TOKEN') == '<REDACTED>'


@pytest.mark.asyncio
async def test_retry_profile_restores_the_whole_context_before_verification(settings, monkeypatch):
    from scraper_agent.auth.detector import AuthDetectionResult
    from scraper_agent.auth.hitl import AuthHandler
    from scraper_agent.config.models import AuthConfig, AuthResolution
    vault = SessionVault(settings)
    state = {'cookies': [], 'origins': [{'origin': 'https://example.com', 'localStorage': [], 'indexedDB': []}]}
    vault.save_storage_state('selected_account', state)
    callback = AsyncMock(return_value=AuthResolution(action='use_profile'))
    handler = AuthHandler(vault, SecretRedactor(), callback)
    context = SimpleNamespace(add_cookies=AsyncMock())
    page = SimpleNamespace(url='https://example.com/dashboard', context=context, goto=AsyncMock(), wait_for_timeout=AsyncMock())
    restore = AsyncMock(return_value=page)
    monkeypatch.setattr('scraper_agent.auth.hitl.AuthDetector.inspect', AsyncMock(return_value=AuthDetectionResult(False, 'unknown', 'ok')))
    resolved, result_page = await handler.handle_challenge(
        SimpleNamespace(url='https://accounts.example.com/signin'), SimpleNamespace(),
        AuthDetectionResult(True, 'login_form', 'sign in'), AuthConfig(profile_name='selected_account'),
        initial_url='https://example.com/dashboard', restore_state_cb=restore,
    )
    assert resolved and result_page is page
    restore.assert_awaited_once_with(state, 'https://example.com/dashboard')
    page.goto.assert_not_awaited()
    context.add_cookies.assert_not_awaited()


@pytest.mark.asyncio
async def test_http_jobs_keep_the_same_profile_directory_after_restart(settings, monkeypatch):
    from scraper_agent import api
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'security', WorkbenchSecurity())
    monkeypatch.setattr(api, 'JOBS', {})
    monkeypatch.setattr(api, 'ARTIFACT_OWNERS', {})
    directories, seen_states = [], []
    class RecorderAgent:
        def __init__(self, **kwargs): self.settings = kwargs['settings']
        async def run(self, *args, **kwargs):
            directories.append(self.settings.data_dir)
            vault = SessionVault(self.settings)
            seen_states.append(vault.load_storage_state('account'))
            vault.save_storage_state('account', {'cookies': [], 'origins': [], 'marker': 'existing-account'})
            raise RuntimeError('Stop after checking profile persistence')
    monkeypatch.setattr(api, 'WebScrapingAgent', RecorderAgent)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://127.0.0.1') as client:
        await client.get('/')
        for attempt in range(2):
            response = await client.post('/api/jobs', json={
                'urls': ['https://example.com'], 'extraction': {'mode': 'markdown_only'},
            })
            assert response.status_code == 200
            job_id = response.json()['job_id']
            for _ in range(30):
                await asyncio.sleep(0)
                if api.JOBS[job_id].status.value == 'failed': break
            if attempt == 0:
                monkeypatch.setattr(api, 'security', WorkbenchSecurity())
                await client.get('/')
    assert directories[0] == directories[1]
    assert seen_states == [None, {'cookies': [], 'origins': [], 'marker': 'existing-account'}]


@pytest.mark.asyncio
@pytest.mark.parametrize(('second_mode', 'save', 'second_profile', 'expected_prompts'), [
    ('auto', True, 'account_a', 1),
    ('interactive', True, 'account_a', 1),
    ('auto', False, 'account_a', 2),
    ('auto', True, 'account_b', 2),
])
async def test_indexeddb_login_survives_a_new_agent_and_respects_account_and_save_choice(
    tmp_path, monkeypatch, second_mode, save, second_profile, expected_prompts,
):
    from scraper_agent.agent import WebScrapingAgent
    from scraper_agent.browser.manager import BrowserManager
    from scraper_agent.config.models import AuthConfig, AuthResolution, CrawlJobRequest, CrawlParams, ExtractionConfig, PaginationConfig
    html = '''<html><title>Dashboard</title><body>Loading<script>
    const openDB = indexedDB.open('firebaseLocalStorageDb',1);
    openDB.onupgradeneeded = () => openDB.result.createObjectStore('firebaseLocalStorage');
    openDB.onsuccess = () => {
      const db = openDB.result;
      function showDashboard() { document.body.innerHTML = '<h1>Authenticated dashboard</h1><p>Crash count: 2</p>'; }
      function putUser(token) {
        return new Promise(resolve => {
          const tx = db.transaction('firebaseLocalStorage','readwrite');
          tx.objectStore('firebaseLocalStorage').put({accessToken:token},'user');
          tx.oncomplete = () => { showDashboard(); resolve(); };
        });
      }
      const getUser = db.transaction('firebaseLocalStorage').objectStore('firebaseLocalStorage').get('user');
      getUser.onsuccess = async () => {
        if (getUser.result) { await putUser('DUMMY_REFRESHED_IDB_TOKEN'); }
        else {
          document.body.innerHTML = '<form><input type="password"><button type="button" id="signin">Sign in</button></form>';
          document.getElementById('signin').onclick = () => putUser('DUMMY_INITIAL_IDB_TOKEN');
        }
      };
    };
    </script></body></html>'''
    class Site(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'text/html')
            self.end_headers()
            self.wfile.write(html.encode())
    server = ThreadingHTTPServer(('127.0.0.1', 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    target = f'http://127.0.0.1:{server.server_port}/dashboard'
    settings = Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out', allowed_networks=['127.0.0.1/32'], auto_resume_auth=False)
    browsers, challenges = [], []
    class CapturingBrowser(BrowserManager):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            browsers.append(self)
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', CapturingBrowser)
    async def sign_in(challenge):
        challenges.append(challenge)
        page = await browsers[-1].new_page()
        await page.locator('#signin').click()
        await page.locator('h1').wait_for()
        return AuthResolution(action='interactive_done', save_session=save)
    try:
        for mode, profile in [('auto', 'account_a'), (second_mode, second_profile)]:
            report = await WebScrapingAgent(settings=settings, auth_callback=sign_in).run(CrawlJobRequest(
                urls=[target], auth=AuthConfig(mode=mode, profile_name=profile),
                params=CrawlParams(max_pages=1, capture_screenshots=False, use_cache=False, total_timeout_s=20),
                pagination=PaginationConfig(mode='none'), extraction=ExtractionConfig(mode='markdown_only'),
            ))
            assert report.status.value == 'completed', report.errors
            assert 'Crash count: 2' in report.items[0]['markdown']
        assert len(challenges) == expected_prompts
        assert len(browsers) == 2
        vault = SessionVault(settings)
        assert vault.has_profile('account_a') == save
        if save and second_profile == 'account_a':
            snapshot = vault.load_storage_state('account_a')
            assert 'DUMMY_REFRESHED_IDB_TOKEN' in json.dumps(snapshot)
            assert 'DUMMY_REFRESHED_IDB_TOKEN' not in json.dumps(report.model_dump(mode='json'))
            assert b'DUMMY_REFRESHED_IDB_TOKEN' not in vault._profile_path('account_a').read_bytes()
            assert any('Loaded saved session' in event for event in report.auth_events)
    finally:
        server.shutdown()
        server.server_close()
