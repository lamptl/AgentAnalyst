"""Real Chromium with virtual Firebase/API responses; no live Firebase or model calls."""
from pathlib import Path

import pytest
from playwright.async_api import async_playwright

from scraper_agent.agent import WebScrapingAgent
from scraper_agent.browser.manager import BrowserManager
from scraper_agent.browser.policy import NavigationPolicy
from scraper_agent.browser.readiness import SNAPSHOT_JS, wait_for_crashlytics_content
from scraper_agent.config.models import AuthConfig, AuthResolution, CrawlJobRequest, CrawlParams, ExtractionConfig, PaginationConfig
from scraper_agent.config.settings import Settings


TARGET = 'https://console.firebase.google.com/project/test/crashlytics/app/ios:test/issues'


@pytest.mark.asyncio
async def test_waits_for_visible_rows_in_a_late_shadow_component():
    async with async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            async def source(route):
                await route.fulfill(content_type='text/html', body='''<header>Firebase</header><main>
                  <div id="loading" role="progressbar">Loading</div><section id="app"></section></main>
                  <script>setTimeout(() => {
                    document.getElementById('loading').remove();
                    document.getElementById('app').attachShadow({mode:'open'}).innerHTML =
                      '<table><tbody><tr><td>NullPointerException</td><td>3 events</td></tr></tbody></table>';
                  }, 1300)</script>''')
            await page.route('**/*', source)
            await page.goto(TARGET)
            assert (await page.evaluate(SNAPSHOT_JS))['state'] == 'loading'
            result = await wait_for_crashlytics_content(page, 5000, lambda: None)
            assert result.state == 'ready' and result.rows == 1
            assert 'NullPointerException' in result.text
        finally:
            await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('state', ['loading', 'empty', 'auth'])
async def test_shell_empty_result_and_permission_wall_are_distinct(state):
    bodies = {
        'loading': '<header>Firebase</header><aside>P Account Notifications</aside><main style="height:400px"></main>',
        'empty': '<header>Firebase</header><main><h1>Crashlytics</h1><p>No issues found</p></main>',
        'auth': '<main>The project does not exist or you do not have permission to list apps in the project</main>',
    }
    async with async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            async def source(route): await route.fulfill(body=bodies[state], content_type='text/html')
            await page.route('**/*', source)
            await page.goto(TARGET)
            if state == 'loading':
                with pytest.raises(TimeoutError, match='page shell was not sent for extraction'):
                    await wait_for_crashlytics_content(page, 1000, lambda: None)
            else:
                assert (await wait_for_crashlytics_content(page, 3000, lambda: None)).state == state
        finally:
            await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('approve', [True, False])
async def test_authenticated_api_requires_exact_consent_before_data_is_extracted(tmp_path, monkeypatch, approve):
    api_origin = 'https://data.example.test:443'
    accepted = []
    challenges = []
    class VirtualFirebaseBrowser(BrowserManager):
        async def start(self, **kwargs):
            context = await super().start(**kwargs)
            async def source(route):
                if route.request.url.startswith('https://data.example.test/'):
                    headers = {'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'Authorization'}
                    if route.request.method == 'OPTIONS':
                        await route.fulfill(status=204, headers=headers)
                    else:
                        accepted.append(route.request.headers.get('authorization'))
                        await route.fulfill(json={'issue': 'NullPointerException', 'events': 3}, headers=headers)
                    return
                await route.fulfill(content_type='text/html', body='''<header>Firebase</header><main>
                  <div id="loading" role="progressbar">Loading</div><div id="issues"></div></main><script>
                  fetch('https://data.example.test/issues',{headers:{Authorization:'Bearer DUMMY_APP_TOKEN'}})
                    .then(r=>r.json()).then(data => setTimeout(() => {
                      document.getElementById('loading').remove();
                      document.getElementById('issues').innerHTML='<table><tbody><tr><td>'+data.issue+'</td><td>'+data.events+' events</td></tr></tbody></table>';
                    },1200)).catch(()=>{});
                  </script>''')
            await context.route('**/*', source)
            return context
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', VirtualFirebaseBrowser)
    async def validate_virtual(policy, url, top_level=True): policy.check_origin(url, top_level)
    monkeypatch.setattr(NavigationPolicy, 'validate', validate_virtual)
    async def consent(challenge):
        challenges.append(challenge)
        assert not accepted
        assert challenge.url == api_origin
        assert 'API' in challenge.reason
        assert challenge.origin_purpose == 'api'
        return AuthResolution(action='approve_origin' if approve else 'abort')
    settings = Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out', origin_approval='ask', auto_resume_auth=False)
    report = await WebScrapingAgent(settings=settings, auth_callback=consent).run(CrawlJobRequest(
        urls=[TARGET], auth=AuthConfig(mode='auto'), params=CrawlParams(max_pages=1, page_timeout_ms=7000,
            capture_screenshots=False, use_cache=False, total_timeout_s=20),
        pagination=PaginationConfig(mode='none'), extraction=ExtractionConfig(mode='markdown_only'),
    ))
    assert len(challenges) == 1
    if approve:
        assert report.status.value == 'completed', report.errors
        assert accepted == ['Bearer DUMMY_APP_TOKEN']
        assert 'NullPointerException' in report.items[0]['markdown']
        assert '3 events' in report.items[0]['markdown']
    else:
        assert report.status.value == 'failed'
        assert not accepted and not report.items


@pytest.mark.asyncio
@pytest.mark.parametrize('remember', [True, False])
async def test_api_discovery_is_batched_and_only_explicitly_remembered_for_later_jobs(tmp_path, monkeypatch, remember):
    origins = ['https://firebase.clients6.google.com', 'https://cloudusersettings-pa.clients6.google.com',
               'https://cloudresourcemanager.clients6.google.com']
    requested = sorted(value + ':443' for value in origins)
    challenges, accepted = [], []
    class VirtualFirebaseBrowser(BrowserManager):
        async def start(self, **kwargs):
            context = await super().start(**kwargs)
            async def source(route):
                if route.request.url.startswith(tuple(origins)):
                    headers = {'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': 'Authorization'}
                    if route.request.method == 'OPTIONS':
                        await route.fulfill(status=204, headers=headers)
                    else:
                        accepted.append(route.request.url)
                        await route.fulfill(json={'ok': True}, headers=headers)
                    return
                urls = ','.join(repr(value + '/data') for value in origins)
                html = '''<main><div id="loading" role="progressbar">Loading</div><div id="issues"></div></main><script>
                  Promise.all(URLS.map(url=>fetch(url,{headers:{Authorization:'Bearer DUMMY_APP_TOKEN'}}))).then(()=>{
                    document.getElementById('loading').remove();
                    document.getElementById('issues').innerHTML='<table><tbody><tr><td>NullPointerException</td><td>3 events</td></tr></tbody></table>';
                  }).catch(()=>{});
                </script>'''.replace('URLS', '[' + urls + ']')
                await route.fulfill(body=html, content_type='text/html')
            await context.route('**/*', source)
            return context
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', VirtualFirebaseBrowser)
    async def validate_virtual(policy, url, top_level=True): policy.check_origin(url, top_level)
    monkeypatch.setattr(NavigationPolicy, 'validate', validate_virtual)
    async def consent(challenge):
        challenges.append(challenge)
        assert challenge.requested_origins == requested
        assert challenge.domain == 'selected_account'
        assert challenge.source_origin == 'https://console.firebase.google.com:443'
        return AuthResolution(action='approve_origin', remember_origins=remember)
    settings = Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out', origin_approval='ask', auto_resume_auth=False)
    req = CrawlJobRequest(urls=[TARGET], auth=AuthConfig(mode='auto', profile_name='selected_account'),
        params=CrawlParams(max_pages=1, page_timeout_ms=7000, capture_screenshots=False, use_cache=False, total_timeout_s=20),
        pagination=PaginationConfig(mode='none'), extraction=ExtractionConfig(mode='markdown_only'))
    for _ in range(2):
        report = await WebScrapingAgent(settings=settings, auth_callback=consent).run(req)
        assert report.status.value == 'completed', report.errors
        assert 'NullPointerException' in report.items[0]['markdown']
    assert len(challenges) == (1 if remember else 2)
    assert len(accepted) == 6
    from scraper_agent.auth.vault import SessionVault
    assert SessionVault(settings).load_remembered_origins('selected_account', TARGET) == (requested if remember else [])


@pytest.mark.asyncio
@pytest.mark.parametrize(('state', 'allow_empty'), [('loading', False), ('empty', False), ('empty', True), ('ready', False)])
async def test_empty_source_loading_timeout_and_model_empty_have_different_reports(tmp_path, monkeypatch, state, allow_empty):
    from scraper_agent.extractor.llm_extractor import LLMExtractionResult
    bodies = {
        'loading': '<header>Firebase</header><main style="height:400px"></main>',
        'empty': '<main><h1>Crashlytics</h1><p>No issues found</p></main>',
        'ready': '<main><table><tbody><tr><td>NullPointerException</td><td>3 events</td></tr></tbody></table></main>',
    }
    class VirtualFirebaseBrowser(BrowserManager):
        async def start(self, **kwargs):
            context = await super().start(**kwargs)
            async def source(route): await route.fulfill(body=bodies[state], content_type='text/html')
            await context.route('**/*', source)
            return context
    monkeypatch.setattr('scraper_agent.crawler.orchestrator.BrowserManager', VirtualFirebaseBrowser)
    async def validate_virtual(policy, url, top_level=True): policy.check_origin(url, top_level)
    monkeypatch.setattr(NavigationPolicy, 'validate', validate_virtual)
    class EmptyModel:
        extract_calls = 0
        async def infer_schema(self, goal):
            assert TARGET in goal
            return None
        async def extract(self, **kwargs):
            self.extract_calls += 1
            assert 'NullPointerException' in kwargs['markdown']
            return LLMExtractionResult(items=[], warnings=['Model returned an empty items array.'],
                prompt_tokens=11, completion_tokens=2, cost_usd=0.001)
    llm = EmptyModel()
    settings = Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out', origin_approval='ask', auto_resume_auth=False)
    report = await WebScrapingAgent(settings=settings, llm_extractor=llm).run(CrawlJobRequest(
        urls=[TARGET], auth=AuthConfig(mode='none'), params=CrawlParams(max_pages=1, page_timeout_ms=1500,
            capture_screenshots=True, use_cache=False, total_timeout_s=10),
        pagination=PaginationConfig(mode='none'), extraction=ExtractionConfig(mode='auto',
            allow_empty=allow_empty, use_vision_fallback=False),
    ))
    assert not report.items
    assert llm.extract_calls == (1 if state == 'ready' else 0)
    assert report.status.value == ('completed' if allow_empty else 'failed')
    assert report.pages[0].final_url == TARGET
    assert Path(report.pages[0].screenshot_path).exists()
    if state == 'ready':
        assert 'Crashlytics rendered 1 row(s)' in report.errors[0]
        assert report.pages[0].tokens_used == 13
        assert report.pages[0].cost_usd == 0.001
        assert report.pages[0].extraction_method == 'llm'
    elif state == 'loading':
        assert 'still loading' in report.errors[0]
    elif not allow_empty:
        assert 'no issues for the current filters' in report.errors[0]
