from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from scraper_agent.auth.detector import AuthDetectionResult
from scraper_agent.auth.hitl import AuthHandler
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.browser.policy import NavigationPolicy
from scraper_agent.config.models import (
    AuthConfig, AuthMode, AuthResolution, CrawlJobRequest, CrawlParams,
    ExtractionConfig, ExtractionMode, JobStatus, PaginationConfig, PaginationMode,
)
from scraper_agent.config.settings import Settings
from scraper_agent.crawler.orchestrator import CrawlOrchestrator
from scraper_agent.extractor.llm_extractor import LLMExtractionResult, LLMExtractor
from scraper_agent.extractor.validation import validate_records


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs', origin_approval='ask', auto_resume_auth=False)


def request(**changes):
    fields = dict(urls=['https://example.com/account'], auth=AuthConfig(mode=AuthMode.NONE),
                  params=CrawlParams(max_pages=1, capture_screenshots=False, use_cache=True, delay_between_pages_s=0),
                  pagination=PaginationConfig(mode=PaginationMode.NONE),
                  extraction=ExtractionConfig(mode=ExtractionMode.MARKDOWN_ONLY), export_formats=['json'])
    fields.update(changes)
    return CrawlJobRequest(**fields)


class FakePage:
    def __init__(self, browser):
        self.browser, self.url = browser, 'about:blank'
    async def goto(self, url, **kwargs):
        self.url = self.browser.redirect or url
        self.browser.navigations.append(url)
        self.browser.last_status = self.browser.status
        return SimpleNamespace(status=self.browser.status)
    async def content(self): return self.browser.html
    async def wait_for_load_state(self, *args, **kwargs): pass
    async def wait_for_timeout(self, *args, **kwargs): pass
    def locator(self, *args):
        from bs4 import BeautifulSoup
        text = BeautifulSoup(self.browser.html, 'lxml').get_text(' ', strip=True)
        return SimpleNamespace(count=AsyncMock(return_value=0), inner_text=AsyncMock(return_value=text))


class FakeBrowser:
    html = '<html><title>Account</title><body><h1>PRIVATE_ACCOUNT_A</h1></body></html>'
    status = 200
    redirect = None
    instances = []
    def __init__(self, *args, **kwargs):
        self.loaded = None
        self.navigations = []
        self.page = FakePage(self)
        self.last_status = None
        self.is_headless = True
        self.context = SimpleNamespace(storage_state=AsyncMock(return_value={'cookies': [], 'origins': []}))
        self.instances.append(self)
    async def start(self, storage_state=None, **kwargs): self.loaded = storage_state
    async def new_page(self): return self.page
    async def goto(self, page, url, **kwargs): return await page.goto(url, **kwargs)
    async def restore_session(self, state, url):
        self.loaded = state
        await self.page.goto(url)
        return self.page
    async def reopen_headful(self, url):
        self.is_headless = False
        await self.page.goto(url)
        return self.page
    def check_navigation(self): pass
    async def close(self): pass


@pytest.fixture
def fake_browser(monkeypatch):
    FakeBrowser.instances = []
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', FakeBrowser)
    monkeypatch.setattr(NavigationPolicy, 'validate', AsyncMock())
    return FakeBrowser


@pytest.mark.asyncio
async def test_selected_account_is_not_overridden_by_domain_or_sso(settings, fake_browser):
    agent = CrawlOrchestrator(settings=settings)
    def state(value):
        return {'cookies': [{'name': 'sid', 'value': value, 'domain': 'example.com', 'path': '/'}], 'origins': []}
    agent._vault.save_storage_state('user_a', state('ACCOUNT_A_TOKEN'))
    agent._vault.save_storage_state('example.com', state('ACCOUNT_B_TOKEN'))
    agent._vault.save_storage_state('accounts.google.com', state('GOOGLE_OTHER_TOKEN'))
    report = await agent.run(request(auth=AuthConfig(mode=AuthMode.PROFILE, profile_name='user_a')))
    assert report.status == JobStatus.COMPLETED
    assert fake_browser.instances[-1].loaded['cookies'][0]['value'] == 'ACCOUNT_A_TOKEN'
    assert len(fake_browser.instances[-1].loaded['cookies']) == 1


@pytest.mark.asyncio
async def test_anonymous_crawl_cannot_read_authenticated_cache(settings, fake_browser, monkeypatch):
    agent = CrawlOrchestrator(settings=settings)
    await agent.run(request(auth=AuthConfig(mode=AuthMode.CREDENTIALS, username='a', password='private-password')))
    monkeypatch.setattr(fake_browser, 'html', '<html><h1>PUBLIC_CONTENT</h1></html>')
    anonymous = await agent.run(request())
    assert 'PRIVATE_ACCOUNT_A' not in json.dumps(anonymous.items)
    assert 'PUBLIC_CONTENT' in json.dumps(anonymous.items)
    assert fake_browser.instances[-1].navigations
    assert not anonymous.pages[0].cache_hit
    # Public cache remains useful after isolation is enforced.
    cached = await agent.run(request())
    assert not fake_browser.instances[-1].navigations
    assert cached.telemetry.cache_hits == 1
    assert cached.pages[0].extraction_method == 'markdown_only'


@pytest.mark.asyncio
async def test_cached_redirect_keeps_actual_source(settings, fake_browser, monkeypatch):
    monkeypatch.setattr(fake_browser, 'redirect', 'https://example.com/canonical')
    agent = CrawlOrchestrator(settings=settings)
    live = await agent.run(request())
    cached = await agent.run(request())
    assert live.items[0]['_meta']['source_url'] == cached.items[0]['_meta']['source_url'] == 'https://example.com/canonical'
    assert cached.pages[0].final_url == 'https://example.com/canonical'
    assert cached.telemetry.cache_hits == 1


@pytest.mark.parametrize('status', [404, 429, 500, 503])
@pytest.mark.asyncio
async def test_http_error_cannot_be_reported_as_success(settings, fake_browser, monkeypatch, status):
    monkeypatch.setattr(fake_browser, 'status', status)
    report = await CrawlOrchestrator(settings=settings).run(request())
    assert report.status == JobStatus.FAILED
    assert not report.items
    assert report.pages[0].success is False
    assert str(status) in report.errors[0]


@pytest.mark.asyncio
async def test_empty_results_fail_unless_explicitly_allowed(settings, fake_browser):
    req = request(extraction=ExtractionConfig(mode=ExtractionMode.CSS, css_selectors={
        'base_selector': '.absent', 'fields': [{'name': 'name'}]}))
    agent = CrawlOrchestrator(settings=settings)
    report = await agent.run(req)
    assert report.status == JobStatus.FAILED
    assert report.pages[0].success is False
    req.extraction.allow_empty = True
    report = await agent.run(req)
    assert report.status == JobStatus.COMPLETED
    assert report.items == []


class FakeLLM:
    _model = 'fake/review'
    def __init__(self): self.extract_calls = 0; self.input = ''
    async def infer_schema(self, prompt): return None
    async def extract(self, markdown, **kwargs):
        self.extract_calls += 1
        self.input = markdown
        return LLMExtractionResult(items=[{'name': 'LLM_ONLY'}])


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', [ExtractionMode.LLM, ExtractionMode.MARKDOWN_ONLY, ExtractionMode.CSS])
async def test_firebase_denial_is_never_extracted_as_a_record(settings, fake_browser, mode):
    monkey_html = '<html><h1>The project does not exist or you do not have permission to list apps in the project</h1><p>Try switching accounts or go back to the homepage</p></html>'
    original_html = fake_browser.html
    fake_browser.html = monkey_html
    llm = FakeLLM()
    try:
        report = await CrawlOrchestrator(settings=settings, llm_extractor=llm).run(request(
            urls=['https://console.firebase.google.com/project/test/crashlytics'],
            extraction=ExtractionConfig(mode=mode),
        ))
    finally:
        fake_browser.html = original_html
    assert report.status == JobStatus.FAILED
    assert not report.items
    assert llm.extract_calls == 0
    assert any('current account lacks permission' in error for error in report.errors), report.errors
    assert not report.pages[0].success


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', [ExtractionMode.AUTO, ExtractionMode.LLM])
async def test_model_404_preserves_content_only_in_auto_mode(settings, fake_browser, mode):
    from scraper_agent.extractor.llm_extractor import LLMModelUnavailableError
    class MissingModel(FakeLLM):
        async def infer_schema(self, prompt):
            raise LLMModelUnavailableError('Model unavailable (HTTP 404 Not Found).')
    llm = MissingModel()
    events = []
    async def emit(event): events.append(event)
    report = await CrawlOrchestrator(settings=settings, llm_extractor=llm, event_callback=emit).run(
        request(extraction=ExtractionConfig(mode=mode)))
    assert llm.extract_calls == 0
    if mode == ExtractionMode.AUTO:
        assert report.status == JobStatus.PARTIAL
        assert 'PRIVATE_ACCOUNT_A' in report.items[0]['markdown']
        assert report.items[0]['_meta']['extraction_method'] == 'markdown_only'
        assert any(event.event_type == 'warning' and 'AUTO switched to markdown_only' in event.message for event in events)
    else:
        assert report.status == JobStatus.FAILED
        assert not report.items


@pytest.mark.asyncio
@pytest.mark.parametrize('contract', ['selectors', 'schema'])
async def test_auto_model_404_preserves_explicit_extraction_contract(settings, fake_browser, contract):
    from scraper_agent.extractor.llm_extractor import LLMModelUnavailableError
    class MissingModel(FakeLLM):
        async def infer_schema(self, prompt): raise LLMModelUnavailableError('HTTP 404 Not Found')
        async def extract(self, **kwargs): raise LLMModelUnavailableError('HTTP 404 Not Found')
    options = {'css_selectors': {'base_selector': 'h1', 'fields': [{'name': 'name', 'attribute': 'text'}]}} if contract == 'selectors' else {'output_schema': SCHEMA}
    report = await CrawlOrchestrator(settings=settings, llm_extractor=MissingModel()).run(
        request(extraction=ExtractionConfig(mode=ExtractionMode.AUTO, **options)))
    if contract == 'selectors':
        assert report.status == JobStatus.COMPLETED
        assert report.items[0]['name'] == 'PRIVATE_ACCOUNT_A'
        assert report.items[0]['_meta']['extraction_method'] == 'deterministic'
    else:
        assert report.status == JobStatus.FAILED
        assert not report.items


@pytest.mark.asyncio
async def test_provider_404_is_typed_without_retry_or_model_switch(settings, monkeypatch):
    from scraper_agent.extractor.llm_extractor import LLMModelUnavailableError
    call = AsyncMock(side_effect=RuntimeError('404 NOT_FOUND model unavailable'))
    monkeypatch.setattr('scraper_agent.extractor.llm_extractor.litellm.acompletion', call)
    extractor = LLMExtractor(model='gemini/test-model', settings=settings)
    with pytest.raises(LLMModelUnavailableError, match='404'):
        await extractor.infer_schema('Extract records')
    assert call.await_count == 1


@pytest.mark.asyncio
async def test_origin_consent_cannot_allow_a_private_destination(settings, monkeypatch):
    from scraper_agent.browser.policy import UnapprovedOriginError
    class RedirectBrowser(FakeBrowser):
        async def goto(self, page, url, **kwargs):
            raise UnapprovedOriginError('http://169.254.169.254:80')
    async def validate_seed(policy, url, top_level=True):
        if url == 'https://example.com/account':
            return
        return await original_validate(policy, url, top_level)
    original_validate = NavigationPolicy.validate
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', RedirectBrowser)
    monkeypatch.setattr(NavigationPolicy, 'validate', validate_seed)
    callback = AsyncMock(return_value=AuthResolution(action='approve_origin'))
    report = await CrawlOrchestrator(settings=settings, auth_callback=callback).run(
        request(auth=AuthConfig(mode=AuthMode.AUTO)))
    assert report.status == JobStatus.FAILED
    assert any('network policy' in error for error in report.errors)
    callback.assert_not_awaited()


@pytest.mark.asyncio
async def test_forced_llm_does_not_use_cached_or_explicit_selectors(settings, fake_browser):
    llm = FakeLLM()
    agent = CrawlOrchestrator(settings=settings, llm_extractor=llm)
    spec = {'base_selector': 'h1', 'fields': [{'name': 'name'}]}
    agent._cache.set_selector_spec('https://example.com/account', 'Extract main content', spec)
    report = await agent.run(request(extraction=ExtractionConfig(mode=ExtractionMode.LLM, css_selectors=spec)))
    assert llm.extract_calls == 1
    assert report.pages[0].extraction_method == 'llm'
    assert report.items[0]['name'] == 'LLM_ONLY'


@pytest.mark.asyncio
async def test_invalid_explicit_schema_fails_before_browser_navigation(settings, fake_browser):
    llm = FakeLLM()
    report = await CrawlOrchestrator(settings=settings, llm_extractor=llm).run(request(
        extraction=ExtractionConfig(mode=ExtractionMode.LLM, output_schema={'items': [{'field': 'title', 'type': 'string'}]}),
    ))
    assert report.status == JobStatus.FAILED
    assert not fake_browser.instances[-1].navigations
    assert llm.extract_calls == 0
    assert len(report.errors) == 1
    assert 'Invalid output_schema at items' in report.errors[0]
    assert len(report.errors[0]) < 250


@pytest.mark.asyncio
async def test_registered_secrets_are_scrubbed_at_every_output_boundary(settings, fake_browser, monkeypatch):
    secret = 'REVIEW_PASSWORD_123!'
    monkeypatch.setattr(fake_browser, 'html', f'<html><body><h1>password={secret}</h1></body></html>')
    events = []
    async def emit(event): events.append(event)
    llm = FakeLLM()
    agent = CrawlOrchestrator(settings=settings, llm_extractor=llm, event_callback=emit)
    await agent.run(request(auth=AuthConfig(mode=AuthMode.CREDENTIALS, password=secret),
                            extraction=ExtractionConfig(mode=ExtractionMode.LLM)))
    assert secret not in llm.input
    await agent._emit('probe', secret, nested={'url': 'https://example.com/?token=' + secret})
    assert secret not in json.dumps(events[-1].model_dump(mode='json'))
    report = await agent.run(request(auth=AuthConfig(mode=AuthMode.CREDENTIALS, password=secret)))
    assert secret not in json.dumps(report.model_dump(mode='json'))
    assert secret not in Path(report.exported_files['json']).read_text()
    assert 'REDACTED' in json.dumps(report.items)


@pytest.mark.asyncio
async def test_interactive_done_respects_failed_verification(settings, monkeypatch):
    async def callback(challenge): return AuthResolution(action='interactive_done', save_session=False)
    handler = AuthHandler(SessionVault(settings), SecretRedactor(), callback)
    monkeypatch.setattr(handler, '_finalize_and_save', AsyncMock(return_value=False))
    page = SimpleNamespace(url='https://example.com/login', content=AsyncMock(return_value='<html>Sign in</html>'))
    resolved, _ = await handler.handle_challenge(page, SimpleNamespace(), AuthDetectionResult(True, 'login_form', 'required'), AuthConfig())
    assert resolved is False


def test_logout_purges_legacy_browser_storage_and_cache(settings):
    from scraper_agent.crawler.cache import CrawlCache
    vault = SessionVault(settings)
    vault.save_storage_state('user_a', {'cookies': [], 'origins': []})
    legacy = settings.data_dir / 'browser_profiles' / 'user_a'
    legacy.mkdir(parents=True)
    (legacy / 'token').write_text('LEGACY_CLEAR_TOKEN')
    cache = CrawlCache(settings)
    cache.set_page('https://example.com/', 'sensitive', 'sensitive', 200)
    assert vault.delete_profile('user_a')
    assert not legacy.exists()
    assert not vault.has_profile('user_a')
    assert cache.get_page('https://example.com/') is None


def test_profile_names_do_not_collapse_ports_or_punctuation(settings):
    vault = SessionVault(settings)
    assert vault._profile_path('user:a') != vault._profile_path('user:b')
    assert vault._profile_path('example.com:8000') != vault._profile_path('example.com:9000')
    assert vault._profile_path('../escape').parent == settings.data_dir / 'profiles'


SCHEMA = {'type': 'object', 'properties': {'items': {'type': 'array', 'items': {
    'type': 'object', 'required': ['name', 'price'], 'properties': {'name': {'type': 'string'}, 'price': {'type': 'number'}}}}}}


def test_output_schema_rejects_missing_and_wrong_type_fields():
    accepted, issues = validate_records([{'price': 'invalid'}, {'name': 'Good', 'price': 2}], SCHEMA)
    assert accepted == [{'name': 'Good', 'price': 2}]
    assert len(issues) == 1


@pytest.mark.asyncio
async def test_extractor_discloses_malformed_chunks_and_schema_rejections(settings, monkeypatch):
    extractor = LLMExtractor(settings=settings)
    async def complete(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"items":[{"price":"invalid"}]}'))], usage=None)
    monkeypatch.setattr(extractor, '_acompletion_with_retry', complete)
    result = await extractor.extract('data', 'extract', 'https://example.com', schema=SCHEMA)
    assert result.items == []
    assert any('output_schema' in warning for warning in result.warnings)
    async def malformed(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{bad'))], usage=None)
    monkeypatch.setattr(extractor, '_acompletion_with_retry', malformed)
    result = await extractor.extract('data', 'extract', 'https://example.com')
    assert result.items == []
    assert any('malformed JSON' in warning for warning in result.warnings)


@pytest.mark.parametrize('url', ['file:///tmp/private.txt', 'javascript:alert(1)', 'data:text/html,secret'])
def test_pagination_rejects_non_http_patterns(url):
    with pytest.raises(ValidationError):
        PaginationConfig(mode=PaginationMode.URL_PATTERN, url_pattern=url)


@pytest.mark.parametrize('url', ['http://127.0.0.1/', 'http://169.254.169.254/', 'http://10.0.0.1/', 'http://[::1]/'])
@pytest.mark.asyncio
async def test_private_destinations_are_blocked_by_default(url):
    with pytest.raises(PermissionError):
        await NavigationPolicy([url]).validate(url)


@pytest.mark.asyncio
async def test_dns_results_are_checked_not_only_hostname(monkeypatch):
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(loop, 'getaddrinfo', AsyncMock(return_value=[(2, 1, 6, '', ('127.0.0.1', 80))]))
    with pytest.raises(PermissionError):
        await NavigationPolicy(['http://public-looking.example']).validate('http://public-looking.example')
    policy = NavigationPolicy(['http://public-looking.example'], allowed_networks=['127.0.0.1/32'])
    await policy.validate('http://public-looking.example')
    with pytest.raises(PermissionError):
        await policy.validate('http://other.example')


@pytest.mark.asyncio
async def test_invalid_job_id_is_rejected(settings):
    with pytest.raises(ValueError, match='job_id'):
        await CrawlOrchestrator(settings=settings).run(request(), job_id='../escape')


@pytest.mark.asyncio
async def test_http_authentication_ownership_and_runner_failures(settings, monkeypatch):
    from scraper_agent import api
    from scraper_agent.http_security import WorkbenchSecurity
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'security', WorkbenchSecurity())
    monkeypatch.setattr(api, 'JOBS', {})
    monkeypatch.setattr(api, 'ARTIFACT_OWNERS', {})
    class BrokenAgent:
        def __init__(self, **kwargs): self.settings = kwargs['settings']
        async def run(self, *args, **kwargs): raise OSError('REVIEW_PRIVATE_ERROR')
    monkeypatch.setattr(api, 'WebScrapingAgent', BrokenAgent)
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as owner:
        assert (await owner.post('/api/jobs', json=request().model_dump(mode='json'))).status_code == 401
        assert (await owner.get('/')).status_code == 200
        assert (await owner.get('/api/tools/schema', headers={'Origin': 'http://evil.invalid'})).status_code == 403
        assert (await owner.get('/api/tools/schema', headers={'Host': 'evil.invalid'})).status_code == 403
        response = await owner.post('/api/jobs', json=request().model_dump(mode='json'))
        job_id = response.json()['job_id']
        for _ in range(30):
            await asyncio.sleep(0)
            job = await owner.get('/api/jobs/' + job_id)
            if job.json()['status'] == 'failed': break
        assert job.json()['status'] == 'failed'
        assert 'REVIEW_PRIVATE_ERROR' not in job.text
        assert api.JOBS[job_id]._auth_future is None
        async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as other:
            await other.get('/')
            assert (await other.get('/api/jobs/' + job_id)).status_code == 404
            assert (await other.post('/api/jobs/' + job_id + '/auth/resume', json={'action': 'abort'})).status_code == 404
            assert (await other.get('/outputs/' + job_id + '/data.json')).status_code == 404
        artifact = await owner.get('/outputs/' + job_id + '/missing.html')
        assert 'sandbox' in artifact.headers['content-security-policy']


@pytest.mark.asyncio
async def test_remote_tokens_create_distinct_principals(settings, monkeypatch):
    from scraper_agent import api
    from scraper_agent.http_security import WorkbenchSecurity
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'security', WorkbenchSecurity())
    settings.allowed_hosts = ['workbench.example']
    transport = httpx.ASGITransport(app=api.app, client=('192.0.2.1', 123))
    async with httpx.AsyncClient(transport=transport, base_url='http://workbench.example') as client:
        assert (await client.get('/')).status_code == 403
        settings.api_tokens = {'alice': SecretStr('alice-token'), 'bob': SecretStr('bob-token')}
        assert (await client.get('/')).status_code == 401
        response = await client.get('/', auth=('alice', 'alice-token'))
        assert response.status_code == 200
        assert 'HttpOnly' in response.headers['set-cookie']
        assert (await client.get('/api/tools/schema')).status_code == 200


@pytest.mark.parametrize('reference', ['$ref', '$dynamicRef', '$recursiveRef'])
def test_external_schema_resolution_is_forbidden(reference):
    with pytest.raises(ValueError, match='External schema'):
        validate_records([{}], {reference: 'https://schema.invalid/private.json'})


def test_schema_local_definitions_remain_usable():
    schema = {'type': 'object', '$defs': {'product': {'type': 'object', 'required': ['price'],
                'properties': {'price': {'type': 'number'}}}},
              'properties': {'items': {'type': 'array', 'items': {'$ref': '#/$defs/product'}}}}
    accepted, issues = validate_records([{'price': 2}, {'price': 'wrong'}], schema)
    assert accepted == [{'price': 2}]
    assert len(issues) == 1


@pytest.mark.asyncio
async def test_limit_truncation_is_not_counted_as_duplicates(settings, fake_browser):
    llm = FakeLLM()
    async def extract(*args, **kwargs):
        return LLMExtractionResult(items=[{'name': 'A'}, {'name': 'B'}])
    llm.extract = extract
    report = await CrawlOrchestrator(settings=settings, llm_extractor=llm).run(request(
        params=CrawlParams(max_items=1, max_pages=1, capture_screenshots=False),
        extraction=ExtractionConfig(mode=ExtractionMode.LLM)))
    assert len(report.items) == 1
    assert report.telemetry.duplicates_dropped == 0
    assert report.telemetry.items_limit_dropped == 1


def test_websocket_auth_origin_and_job_ownership(settings, monkeypatch):
    from scraper_agent import api
    from scraper_agent.http_security import WorkbenchSecurity
    from starlette.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'security', WorkbenchSecurity())
    settings.api_token = SecretStr('socket-token')
    with TestClient(api.app, base_url='http://127.0.0.1') as client:
        with pytest.raises(WebSocketDisconnect) as denied:
            with client.websocket_connect('ws://127.0.0.1/ws/jobs/nonexistent'):
                pass
        assert denied.value.code == 1008
        assert client.get('/', auth=('scraper', 'socket-token')).status_code == 200
        with pytest.raises(WebSocketDisconnect) as denied:
            with client.websocket_connect('ws://127.0.0.1/ws/jobs/nonexistent', headers={'Origin': 'http://evil.invalid'}):
                pass
        assert denied.value.code == 1008
        with client.websocket_connect('ws://127.0.0.1/ws/jobs/nonexistent', headers={'Origin': 'http://127.0.0.1'}) as ws:
            assert ws.receive_json()['type'] == 'error'


@pytest.mark.asyncio
async def test_api_principals_use_separate_vault_directories(settings, monkeypatch):
    from scraper_agent import api
    from scraper_agent.http_security import WorkbenchSecurity
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'security', WorkbenchSecurity())
    directories = []
    class RecorderAgent:
        def __init__(self, **kwargs): directories.append(kwargs['settings'].data_dir)
        async def run(self, *args, **kwargs): raise RuntimeError('stop after recording')
    monkeypatch.setattr(api, 'WebScrapingAgent', RecorderAgent)
    transport = httpx.ASGITransport(app=api.app)
    for _ in range(2):
        async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as client:
            await client.get('/')
            await client.post('/api/jobs', json=request().model_dump(mode='json'))
            await asyncio.sleep(0.01)
    assert len(directories) == 2
    assert directories[0] != directories[1]
    assert all(path.parent == settings.data_dir / 'http_users' for path in directories)


def test_parallel_vault_creation_preserves_one_key(settings):
    from concurrent.futures import ThreadPoolExecutor
    def save(index):
        vault = SessionVault(settings)
        vault.save_storage_state(f'user_{index}', {'cookies': [], 'origins': [], 'marker': index})
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(save, range(12)))
    vault = SessionVault(settings)
    assert all(vault.load_storage_state(f'user_{index}')['marker'] == index for index in range(12))


@pytest.mark.asyncio
async def test_blank_token_is_not_an_authentication_bypass(settings, monkeypatch):
    from scraper_agent import api
    from scraper_agent.http_security import WorkbenchSecurity
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'security', WorkbenchSecurity())
    settings.allowed_hosts = ['workbench.example']
    settings.api_token = SecretStr('')
    settings.api_tokens = {'empty': SecretStr('')}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app, client=('192.0.2.1', 123)), base_url='http://workbench.example') as client:
        assert (await client.get('/api/tools/schema')).status_code == 403
