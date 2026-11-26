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
