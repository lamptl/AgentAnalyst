"""Browser check of confirmation, pending/error states and stale-job events after clearing."""
import asyncio
from pathlib import Path

import pytest
from playwright.async_api import async_playwright


@pytest.mark.asyncio
@pytest.mark.parametrize('app', ['scraper_agent', 'analyst_agent'])
async def test_clear_button_confirms_and_does_not_reopen_old_job_state(app):
    root = Path(__file__).resolve().parents[2]
    html = (root / app / app / 'web' / 'index.html').read_text()
    release = asyncio.Event()
    calls, errors = [], []
    fail = False
    async with async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            page.on('pageerror', lambda error: errors.append(str(error)))
            await page.add_init_script('''window.WebSocket = class {
                constructor() { window.__socket = this; }
                close() { this.closed = true; }
                emit(data) { this.onmessage({data:JSON.stringify(data)}); }
            };''')
            async def route(request):
                url = request.request.url
                if url == 'http://127.0.0.1/workbench':
                    await request.fulfill(body=html, content_type='text/html')
                elif '/api/ai/assets/' in url:
                    name = url.rsplit('/', 1)[-1]
                    asset = root / 'agent_ai/agent_ai/web' / name
                    await request.fulfill(body=asset.read_text(), content_type='text/css' if name.endswith('css') else 'application/javascript')
                elif url.endswith('/api/config/defaults'):
                    await request.fulfill(json={'has_llm_key': False, 'default_extract_mode': 'markdown_only',
                        'available_models': [], 'default_model': '', 'skills': [], 'available_scrape_jobs': []})
                elif url.endswith('/api/jobs'):
                    await request.fulfill(json={'job_id': 'old_job'} if request.request.method == 'POST' else {'jobs': []})
                elif url.endswith('/api/storage/clear'):
                    calls.append(request.request.post_data_json)
                    await release.wait()
                    await request.fulfill(status=500 if fail else 200,
                        json={'detail': 'Cleanup failed. Please retry.'} if fail else
                        {'status': 'cleared', 'profiles': 2, 'cache_pages': 4, 'cache_selectors': 1, 'cancelled_jobs': 1})
                else:
                    await request.fulfill(body='', content_type='application/javascript')
            await page.route('**/*', route)
            await page.goto('http://127.0.0.1/workbench')
            await page.add_style_tag(content='.hidden{display:none}')
            await page.locator('#storageSettings').evaluate('details => details.open = true')
            if app == 'analyst_agent':
                await page.locator('[data-input-tab="paneScraperOut"]').click()
                await page.locator('#sourcePaths').evaluate('details => details.open = true')
                await page.locator('#goal').fill('Summarize these records.')
            async def dismiss(dialog): await dialog.dismiss()
            async def accept(dialog):
                assert 'profile' in dialog.message and 'job' in dialog.message
                await dialog.accept()
            page.once('dialog', dismiss)
            await page.locator('#clearStorageBtn').click()
            assert not calls
            form_id, run_id = ('crawlForm', 'submitBtn') if app == 'scraper_agent' else ('analystForm', 'runBtn')
            field_id = 'urls' if app == 'scraper_agent' else 'dataSources'
            await page.locator('#' + field_id).fill('https://example.com' if app == 'scraper_agent' else '/tmp/source.json')
            await page.locator('#' + form_id).evaluate('form=>form.requestSubmit()')
            await page.wait_for_function('window.__socket !== undefined')
            page.once('dialog', accept)
            await page.locator('#clearStorageBtn').click()
            await page.wait_for_function("document.getElementById('clearStorageBtn').disabled")
            assert await page.locator('#' + run_id).is_disabled()
            release.set()
            await page.wait_for_function("document.getElementById('clearStorageStatus').textContent.includes('2 profile')")
            assert calls == [{'confirm': True}]
            assert not await page.locator('#clearStorageBtn').is_disabled()
            assert not await page.locator('#' + run_id).is_disabled()
            assert await page.evaluate('window.__socket.closed') is True
            await page.evaluate("window.__socket.emit({type:'failed',error:'Stale job event'})")
            assert await page.locator('#statusText').inner_text() == 'IDLE'
            assert await page.locator('#' + field_id).input_value()
            fail = True
            page.once('dialog', accept)
            await page.locator('#clearStorageBtn').click()
            await page.wait_for_function("document.getElementById('clearStorageStatus').textContent === 'Cleanup failed. Please retry.'")
            assert not await page.locator('#clearStorageBtn').is_disabled()
            assert not await page.locator('#' + run_id).is_disabled()
            assert errors == []
        finally:
            release.set()
            await browser.close()
