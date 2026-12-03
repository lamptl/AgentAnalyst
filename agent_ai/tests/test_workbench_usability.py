from pathlib import Path
import os

import pytest

from test_normalization_ui import workbench_page


@pytest.mark.asyncio
@pytest.mark.parametrize('workbench', ['analyst_agent', 'scraper_agent'])
async def test_language_switch_preserves_requests_and_source_content(workbench):
    async with workbench_page(workbench) as ui:
        page = ui.page
        await page.locator(ui.field).fill('Website: giữ nguyên yêu cầu 007, 098 và ngày 01/12/2026')
        original = await page.locator(ui.field).input_value()
        output = '#skillDetailView' if workbench == 'analyst_agent' else '#tableContainer'
        await page.locator(output).evaluate("element => element.textContent = 'Completed: Website 007'")
        await page.locator('[data-language="vi"]').click()
        await page.wait_for_function("document.documentElement.lang === 'vi'")
        assert 'Kết nối AI' in await page.locator('#aiConnectionButton').inner_text()
        assert await page.locator(ui.field).input_value() == original
        assert await page.locator(output).text_content() == 'Completed: Website 007'
        assert await page.locator('[data-normalize-preview]').inner_text() == 'Xem trước với AI'
        await page.locator('[data-language="en"]').click()
        assert await page.locator('#aiConnectionButton').inner_text() == 'AI Connection'
        assert await page.locator('[data-normalize-preview]').inner_text() == 'Review with AI'
        assert await page.locator(ui.field).input_value() == original
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize('workbench', ['analyst_agent', 'scraper_agent'])
async def test_language_choice_is_remembered_across_ports(workbench):
    async with workbench_page(workbench) as ui:
        await ui.page.goto('http://localhost:8000/')
        await ui.page.locator('[data-language="vi"]').click()
        assert await ui.page.locator('.workspace-nav a').last.get_attribute('href') == 'http://localhost:8001/'
        await ui.page.locator('.workspace-nav a').last.click()
        await ui.page.wait_for_function("document.documentElement.lang === 'vi'")
        assert await ui.page.locator('#aiConnectionButton').inner_text() == 'Kết nối AI'
        await ui.page.locator('[data-language="en"]').click()
        await ui.page.locator('.workspace-nav a').first.click()
        await ui.page.wait_for_function("document.documentElement.lang === 'en'")
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize('workbench', ['analyst_agent', 'scraper_agent'])
async def test_layout_fits_mobile_tablet_and_desktop(workbench):
    async with workbench_page(workbench) as ui:
        page = ui.page
        for language in ['en', 'vi']:
            await page.locator(f'[data-language="{language}"]').click()
            for width in [280, 360, 768, 1280, 1440]:
                await page.set_viewport_size({'width': width, 'height': 900})
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (workbench, language, width)
                assert await page.locator('.workbench-controls').is_visible()
                if width >= 1100:
                    controls = await page.locator('.workbench-controls').bounding_box()
                    output = await page.locator('.workbench-output').bounding_box()
                    assert abs(controls['y'] - output['y']) < 2
                    assert controls['x'] < output['x']
            await page.screenshot(path=f'/private/tmp/{workbench}-reviewed-{language}.png', full_page=True)
        assert not ui.errors


@pytest.mark.asyncio
async def test_website_can_be_added_without_opening_advanced_settings():
    async with workbench_page('analyst_agent') as ui:
        page = ui.page
        await page.locator('[data-input-tab="paneScrapeConfig"]').click()
        await page.locator('#quickSourceUrl').fill('https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/')
        await page.locator('#addQuickSourceBtn').click()
        assert not await page.locator('#scrapeConfigModal').is_visible()
        assert await page.evaluate('configuredScrapeTasks.length') == 2
        assert await page.evaluate('configuredScrapeTasks[1].urls[0]') == 'https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/'
        assert await page.evaluate('configuredScrapeTasks[1].max_pages') == 3
        await page.locator('#quickSourceUrl').fill('https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/')
        await page.locator('#addQuickSourceBtn').click()
        assert await page.evaluate('configuredScrapeTasks.length') == 2
        await page.locator('#quickSourceUrl').fill('invalid-link')
        await page.locator('#addQuickSourceBtn').click()
        assert await page.locator('#formNotice').is_visible()
        assert await page.locator('#quickSourceUrl').get_attribute('aria-invalid') == 'true'
        assert not ui.jobs and not ui.calls


@pytest.mark.asyncio
async def test_unfinished_website_input_does_not_block_running_saved_data():
    async with workbench_page('analyst_agent') as ui:
        page = ui.page
        await page.locator('[data-input-tab="paneScrapeConfig"]').click()
        await page.locator('#quickSourceUrl').fill('unfinished-link')
        await page.locator('[data-input-tab="paneScraperOut"]').click()
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').click()
        await page.locator(ui.form).evaluate('form => form.requestSubmit()')
        await page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
        assert len(ui.jobs) == 1
        assert 'unfinished-link' not in str(ui.jobs)
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize('workbench', ['analyst_agent', 'scraper_agent'])
async def test_ai_questions_can_be_answered_in_place_before_running(workbench):
    async with workbench_page(workbench, 'questions') as ui:
        page = ui.page
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-answer]').wait_for()
        assert not ui.jobs
        await page.locator('[data-normalize-answer]').fill('All published prizes, preserving 007 and 098.')
        await page.locator('[data-normalize-answers]').click()
        assert 'All published prizes, preserving 007 and 098.' in await page.locator(ui.field).input_value()
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').click()
        await page.locator(ui.form).evaluate('form => form.requestSubmit()')
        await page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
        assert len(ui.calls) == 2 and len(ui.jobs) == 1
        assert not ui.errors


@pytest.mark.asyncio
async def test_source_tabs_and_dialog_support_keyboard_navigation():
    async with workbench_page('analyst_agent') as ui:
        page = ui.page
        website = page.locator('[data-input-tab="paneScrapeConfig"]')
        await website.click()
        await website.focus()
        await page.keyboard.press('ArrowRight')
        assert await page.locator('[data-input-tab="paneScraperOut"]').get_attribute('aria-selected') == 'true'
        await page.keyboard.press('Home')
        assert await website.get_attribute('aria-selected') == 'true'
        await page.locator('#addScrapeTaskBtn').click()
        modal = page.locator('#scrapeConfigModal')
        assert await modal.is_visible()
        assert await modal.get_attribute('role') == 'dialog'
        assert await modal.evaluate('element => element.contains(document.activeElement)')
        await page.keyboard.press('Escape')
        assert not await modal.is_visible()
        assert await page.locator('#addScrapeTaskBtn').evaluate('element => document.activeElement === element')
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize('workbench', ['analyst_agent', 'scraper_agent'])
async def test_automated_accessibility_in_both_languages(workbench):
    default = Path(__file__).parents[1] / 'ui/node_modules/axe-core/axe.min.js'
    axe = Path(os.environ.get('AGENT_UI_AXE_PATH', str(default)))
    if not axe.is_file(): pytest.skip('Install agent_ai/ui dev dependencies or set AGENT_UI_AXE_PATH to run axe checks.')
    async with workbench_page(workbench) as ui:
        page = ui.page
        await page.add_script_tag(content=axe.read_text())
        for language in ['en', 'vi']:
            await page.locator(f'[data-language="{language}"]').click()
            for state in ['default', 'settings', 'dialog']:
                if state == 'settings':
                    await page.locator('#analysisAdvanced' if workbench == 'analyst_agent' else '#scraperAdvanced').evaluate('details => details.open = true')
                    if workbench == 'analyst_agent': await page.locator('#analysisTools').evaluate('details => details.open = true')
                if state == 'dialog': await page.locator('#aiConnectionButton').click()
                result = await page.evaluate("""async () => {
                  const result = await axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}});
                  return result.violations.map(v => ({id: v.id, help: v.help, nodes: v.nodes.map(n => ({target: n.target, summary: n.failureSummary}))}));
                }""")
                assert result == [], (workbench, language, state, result)
                if state == 'dialog': await page.keyboard.press('Escape')
        assert not ui.errors


@pytest.mark.asyncio
async def test_collection_settings_keep_css_and_pagination_configuration():
    async with workbench_page('analyst_agent') as ui:
        page = ui.page
        await page.locator('[data-input-tab="paneScrapeConfig"]').click()
        await page.locator('#addScrapeTaskBtn').click()
        await page.locator('#stUrls').fill('https://example.org/results')
        await page.locator('#stExtractMode').select_option('css')
        await page.locator('#stPagination').select_option('url_pattern')
        await page.locator('#stPagePattern').fill('https://example.org/page-{page}')
        await page.locator('#stCssSelectors').fill('{invalid-json')
        await page.locator('#saveScrapeTaskBtn').click()
        assert await page.locator('#scrapeConfigModalNotice').is_visible()
        assert await page.locator('#scrapeConfigModal').is_visible()
        spec = '{"base_selector":".result","fields":[{"name":"number","selector":"b","attribute":"text"}]}'
        await page.locator('#stCssSelectors').fill(spec)
        await page.locator('#saveScrapeTaskBtn').click()
        assert not await page.locator('#scrapeConfigModal').is_visible()
        task = await page.evaluate('configuredScrapeTasks.at(-1)')
        assert task['url_pattern'] == 'https://example.org/page-{page}'
        assert task['css_selectors']['fields'][0]['name'] == 'number'
        assert task['extract_mode'] == 'css'
        assert not ui.errors


@pytest.mark.asyncio
async def test_reports_are_readable_and_keep_untrusted_content_as_text():
    async with workbench_page('analyst_agent') as ui:
        page = ui.page
        markdown = '## Observed results\n\n- **Two records**\n- Preserve `007`\n\n| Number | Count |\n| --- | --- |\n| 007 | 2 |\n\n[Source](https://example.com/results)\n[Unsafe](javascript:alert(1))\n\n<img src=x onerror="window.__pwned=1">'
        report = {'analysis_id': 'preview', 'executive_summary': 'Test data only.',
                  'buffer_summary': {'unique_items_count': 2, 'duplicates_removed': 0},
                  'verification': {'passed': True, 'score': 100, 'total_citations_checked': 2, 'valid_citations_count': 2},
                  'skill_results': {'executive_report': {'skill_id': 'executive_report', 'skill_name': 'Report',
                    'category': 'reporting', 'summary': 'Two observed records.', 'markdown_content': markdown}}}
        await page.evaluate("report => {renderReport(report); document.getElementById('statusText').textContent = 'COMPLETED';}", report)
        prose = page.locator('.report-prose')
        await prose.wait_for(state='visible')
        assert await prose.locator('table th').count() == 2
        assert await prose.locator('td').first.text_content() == '007'
        assert await prose.locator('strong').inner_text() == 'Two records'
        assert await prose.locator('img,script').count() == 0
        assert await prose.locator('a').count() == 1
        assert await prose.locator('a').get_attribute('href') == 'https://example.com/results'
        assert await page.evaluate('window.__pwned') is None
        original = await prose.inner_text()
        await page.screenshot(path='/private/tmp/analyst-report-reviewed-en.png', full_page=True)
        await page.locator('[data-language="vi"]').click()
        assert await prose.inner_text() == original
        await page.set_viewport_size({'width': 360, 'height': 900})
        assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        await page.screenshot(path='/private/tmp/analyst-report-reviewed-vi-mobile.png', full_page=True)
        assert not ui.errors
