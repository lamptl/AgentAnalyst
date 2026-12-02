"""Optional real-browser security regression (uses an already installed Chromium)."""
import json
from pathlib import Path

import pytest

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.config.models import AnalysisMode, AnalysisRequest
from analyst_agent.config.settings import AnalystSettings
from analyst_agent.http_security import ARTIFACT_CSP

playwright = pytest.importorskip('playwright.async_api')


@pytest.mark.asyncio
@pytest.mark.parametrize("sandbox", [False, True])
async def test_generated_artifacts_render_untrusted_text_without_execution(tmp_path, sandbox):
    settings = AnalystSettings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs')
    payload = '</script><script>window.__pwned=1</script>'
    markup = '<img src=x onerror="window.__pwned=2">'
    path = tmp_path / 'records.json'
    path.write_text(json.dumps([{'name': payload, 'note': markup, 'price' + payload: 12,
                                'url': 'javascript:window.__pwned=3'}]))
    report = await DataAnalystAgent(settings=settings).run(AnalysisRequest(
        data_sources=[str(path)], mode=AnalysisMode.DETERMINISTIC_ONLY,
        skills=['chart_power', 'ui_ux_designer']))
    async with playwright.async_playwright() as manager:
        if not Path(manager.chromium.executable_path).exists():
            pytest.skip('Chromium is not installed; run playwright install chromium for browser checks.')
        browser = await manager.chromium.launch(headless=True)
        try:
            for key in ('charts_dashboard_html', 'ui_prototype_html'):
                page = await browser.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                html = Path(report.exported_files[key]).read_text()
                async def route(request):
                    if request.request.url == 'http://127.0.0.1/artifact':
                        await request.fulfill(body=html, content_type='text/html', headers={'Content-Security-Policy': ARTIFACT_CSP} if sandbox else {})
                    elif 'chart.js' in request.request.url:
                        await request.fulfill(body='window.Chart = class {constructor(){window.__charts=(window.__charts||0)+1}};', content_type='application/javascript')
                    else:
                        await request.fulfill(body='', content_type='application/javascript')
                await page.route('**/*', route)
                await page.goto('http://127.0.0.1/artifact')
                assert await page.evaluate('window.__pwned') is None
                assert await page.locator('img').count() == 0
                assert errors == []
                if key == 'ui_prototype_html':
                    assert await page.locator('h3').inner_text() == payload
                    assert markup in await page.locator('#cards').inner_text()
                    assert await page.locator('#cards a').get_attribute('href') == '#'
                    await page.locator('#q').fill('no_matching_record')
                    assert await page.locator('#cards > div').count() == 0
                    await page.locator('#q').fill('')
                    assert await page.locator('#cards > div').count() == 1
                else:
                    assert await page.evaluate('window.__charts') >= 2
                    assert payload in await page.locator('body').inner_text()
                if sandbox:
                    boundary = await page.evaluate("""async () => {
                        let cookieReadable = true, apiReadable = true;
                        try { document.cookie; } catch { cookieReadable = false; }
                        try { await fetch('/api/jobs'); } catch { apiReadable = false; }
                        return {cookieReadable, apiReadable};
                    }""")
                    assert boundary == {'cookieReadable': False, 'apiReadable': False}
                await page.close()
        finally:
            await browser.close()


@pytest.mark.asyncio
async def test_scrape_task_sso_preset_and_sign_in_resume():
    html = (Path(__file__).parents[1] / 'analyst_agent' / 'web' / 'index.html').read_text()
    payloads, resolutions, errors = [], [], []
    async with playwright.async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))
            await page.add_init_script("""window.WebSocket = class {
                constructor() { window.__socket = this; }
                close() {}
                emit(data) { this.onmessage({data: JSON.stringify(data)}); }
            };""")
            async def route(request):
                url = request.request.url
                if url == 'http://127.0.0.1/workbench':
                    await request.fulfill(body=html, content_type='text/html')
                elif url.endswith('/api/config/defaults'):
                    await request.fulfill(json={'has_llm_key': False, 'skills': [], 'available_models': []})
                elif url.endswith('/api/jobs'):
                    if request.request.method == 'POST':
                        payloads.append(request.request.post_data_json)
                        await request.fulfill(json={'job_id': 'sso_test', 'status': 'pending'})
                    else:
                        await request.fulfill(json={'jobs': []})
                elif url.endswith('/auth/resume'):
                    resolutions.append(request.request.post_data_json)
                    # Re-prompt before the previous response arrives. It must stay visible.
                    reason = 'Sign in' if request.request.post_data_json['action'] == 'approve_origin' else 'Complete 2FA'
                    await page.evaluate("reason => window.__socket.emit({type:'auth_challenge', challenge:{reason,is_headful:true}})", reason)
                    await request.fulfill(json={'status': 'resumed'})
                else:
                    await request.fulfill(body='', content_type='application/javascript')
            await page.route('**/*', route)
            await page.goto('http://127.0.0.1/workbench')
            await page.add_style_tag(content='.hidden {display:none} [hidden] {display:none}')
            await page.locator('#addScrapeTaskBtn').evaluate('el => el.click()')
            await page.locator('#stUrls').fill('https://console.firebase.google.com/project/test/crashlytics')
            await page.locator('#stGoogleSsoBtn').click()
            assert await page.locator('#stAuthMode').input_value() == 'interactive'
            assert not await page.locator('#stHeadless').is_checked()
            await page.locator('#saveScrapeTaskBtn').click()
            await page.locator('#analystForm').evaluate('form => form.requestSubmit()')
            await page.wait_for_function('window.__socket !== undefined')
            task = payloads[0]['scrape_tasks'][0]
            assert 'https://accounts.google.com' in task['auth_allowed_origins']
            assert task['auth_mode'] == 'interactive' and task['headless'] is False
            await page.evaluate("window.__socket.emit({type:'auth_challenge',challenge:{challenge_type:'access_denied',reason:'Firebase project access denied'}})")
            assert await page.locator('#scrapeAuthSwitchBtn').is_visible()
            assert not await page.locator('#scrapeAuthProfileBtn').is_visible()
            await page.locator('#scrapeAuthSwitchBtn').click()
            await page.wait_for_function("!document.getElementById('scrapeAuthSwitchBtn').disabled")
            assert resolutions[-1]['action'] == 'switch_account'
            await page.evaluate("""window.__socket.emit({type:'auth_challenge',challenge:{
                challenge_type:'origin_approval',reason:'Review APIs',url:'https://accounts.google.com:443',is_headful:true,
                requested_origins:['https://accounts.google.com:443','https://firebase.clients6.google.com:443'],
                domain:'chosen',source_origin:'https://console.firebase.google.com:443',origin_purpose:'api'
            }})""")
            assert await page.locator('#scrapeAuthApproveBtn').is_visible()
            assert not await page.locator('#scrapeAuthDoneBtn').is_visible()
            assert 'https://firebase.clients6.google.com:443' in await page.locator('#scrapeAuthReason').inner_text()
            assert not await page.locator('#scrapeRememberOrigins').is_checked()
            await page.locator('#scrapeRememberOrigins').check()
            await page.locator('#scrapeAuthApproveBtn').click()
            await page.wait_for_function("!document.getElementById('scrapeAuthDoneBtn').disabled")
            assert resolutions[-1] == {'action': 'approve_origin', 'save_session': True, 'remember_origins': True}
            assert await page.locator('#scrapeAuthPanel').is_visible()
            assert await page.locator('#scrapeAuthDoneBtn').is_visible()
            assert not await page.locator('#scrapeAuthApproveBtn').is_visible()
            await page.evaluate("""window.__socket.emit({type:'auth_challenge',challenge:{
                reason:'Sign in to continue',url:'https://accounts.google.com/signin',is_headful:true
            }})""")
            assert await page.locator('#scrapeAuthPanel').is_visible()
            assert not await page.locator('#scrapeAuthOpenBtn').is_visible()
            await page.locator('#scrapeAuthDoneBtn').click()
            await page.wait_for_function("!document.getElementById('scrapeAuthDoneBtn').disabled")
            assert resolutions[-1] == {'action': 'interactive_done', 'save_session': True}
            assert await page.locator('#scrapeAuthPanel').is_visible()
            assert 'Complete 2FA' in await page.locator('#scrapeAuthReason').inner_text()
            await page.evaluate("window.__socket.emit({type:'auth_resumed'})")
            assert not await page.locator('#scrapeAuthPanel').is_visible()
            assert await page.locator('#statusText').inner_text() == 'RUNNING'
            await page.evaluate("window.__socket.emit({type:'completed',status:'failed',report:null,error:'Unapproved origin: https://other.example'})")
            assert await page.locator('#statusText').inner_text() == 'FAILED'
            assert not await page.locator('#runBtn').is_disabled()
            assert not await page.locator('#scrapeAuthPanel').is_visible()
            assert 'Unapproved origin' in await page.locator('#logConsole').inner_text()
            assert errors == []
        finally:
            await browser.close()
