import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest


@asynccontextmanager
async def workbench_page(workbench, scenario="success"):
    playwright = pytest.importorskip("playwright.async_api")
    root = Path(__file__).resolve().parents[2]
    html = (root / workbench / workbench / "web/index.html").read_text()
    assets = root / "agent_ai/agent_ai/web"
    calls, jobs, errors = [], [], []
    waiting, release = asyncio.Event(), asyncio.Event()
    async with playwright.async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1100, "height": 900}, timezone_id="Asia/Ho_Chi_Minh")
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.add_init_script("window.WebSocket=class{close(){}}; window.alert=()=>{};")
            async def route(route):
                request = route.request
                parsed = urlsplit(request.url)
                path = parsed.path + ('?' + parsed.query if parsed.query else '')
                if path == "/":
                    await route.fulfill(body=html, content_type="text/html")
                elif path.startswith("/api/ai/assets/"):
                    name = path.rsplit("/", 1)[-1]
                    await route.fulfill(body=(assets / name).read_text(),
                        content_type="text/css" if name.endswith("css") else "application/javascript")
                elif path == "/api/config/defaults":
                    from analyst_agent.skills_engine.registry import BUILTIN_SKILLS
                    await route.fulfill(json={"has_llm_key": True, "default_model": "codex/test-model",
                        "available_models": ["codex/test-model"], "skills": [skill.model_dump() for skill in BUILTIN_SKILLS], "available_scrape_jobs": [],
                        "default_extract_mode": "auto"})
                elif path == "/api/ai/normalize":
                    value = request.post_data_json
                    calls.append(value)
                    if scenario == "stale":
                        waiting.set()
                        await release.wait()
                    if scenario == "failure":
                        await route.fulfill(status=503, json={"detail": "AI quota exceeded. Retry or turn off normalization."})
                        return
                    needs_answers = scenario == "questions" and 'All published prizes' not in str(value)
                    await route.fulfill(json={"normalized_goal": "Normalized analysis goal" if value["goal"] else "",
                        "normalized_extraction_prompts": ["Normalized extraction instructions"] * len(value["extraction_prompts"]),
                        "assumptions": ['Two calendar months. <img src=x onerror="window.__pwned=1">'],
                        "warnings": ["Historical frequency does not prove a future probability."],
                        "recommended_skills": ["slide_deck_builder", "forecast_prediction"] if scenario == "recommendations" and value["workbench"] == "analyst" else [],
                        "recommended_params": {"scenario_metric": "price_num", "export_formats": ["csv"], "max_pages": 12, "max_items": 50} if scenario == "recommendations" else {},
                        "questions": ["Which prize groups?"] if needs_answers else [],
                        "ready": not needs_answers, "model": "codex/test-model"})
                elif path == "/api/jobs" and request.method == "POST":
                    jobs.append(request.post_data_json)
                    await route.fulfill(json={"job_id": "normalized-job"})
                elif path == "/api/jobs":
                    await route.fulfill(json={"jobs": []})
                elif path.startswith("/api/ai/connection"):
                    await route.fulfill(json={"primary": {"provider": "codex"}, "connected": True,
                        "installed": True, "provider": "codex", "models": [], "pending": False})
                else:
                    await route.fulfill(body="", content_type="application/javascript")
            await page.route("**/*", route)
            await page.goto("http://127.0.0.1/")
            await page.add_style_tag(content=".hidden{display:none}")
            await page.wait_for_function("!document.querySelector('[data-normalize-preview]').disabled")
            if workbench == "analyst_agent":
                await page.locator('[data-input-tab="paneScraperOut"]').click()
                await page.locator('#sourcePaths').evaluate('details => details.open = true')
                await page.locator("#dataSources").fill("/tmp/sample.json")
                await page.locator("#goal").fill("Original analysis goal")
                await page.evaluate("""configuredScrapeTasks = [{urls: ['https://example.com'],
                    prompt: 'Original extraction instructions', max_pages: 7,
                    auth_mode: 'credentials', username: 'PRIVATE_USER', password: 'PRIVATE_PASSWORD'}]""")
                field, form, submit = "#goal", "#analystForm", "#runBtn"
            else:
                await page.locator("#urls").fill("https://example.com")
                await page.locator("#prompt").fill("Original extraction instructions")
                await page.locator("#maxPages").fill("7")
                field, form, submit = "#prompt", "#crawlForm", "#submitBtn"
            yield SimpleNamespace(page=page, calls=calls, jobs=jobs, errors=errors, waiting=waiting,
                release=release, field=field, form=form, submit=submit)
        finally:
            release.set()
            await browser.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
async def test_preview_run_reuses_normalized_request_and_preserves_config(workbench):
    async with workbench_page(workbench) as ui:
        page = ui.page
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').wait_for()
        assert (await page.locator(ui.field).input_value()).startswith("Original")
        await page.locator('[data-normalize-apply]').click()
        assert (await page.locator(ui.field).input_value()).startswith("Normalized")
        assert len(ui.calls) == 1
        assert ui.calls[0]["timezone"] == "Asia/Saigon" or ui.calls[0]["timezone"] == "Asia/Ho_Chi_Minh"
        assert "PRIVATE_" not in str(ui.calls)
        assert await page.locator("#requestNormalizer img").count() == 0
        assert await page.evaluate("window.__pwned") is None
        await page.set_viewport_size({"width": 360, "height": 800})
        await page.locator("#requestNormalizer").screenshot(path=f"/private/tmp/prompt-normalization-{workbench}.png")
        await page.locator(ui.form).evaluate("form => form.requestSubmit()")
        await page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
        assert len(ui.calls) == 1 and len(ui.jobs) == 1
        if workbench == "analyst_agent":
            assert ui.jobs[0]["goal"] == "Normalized analysis goal"
            assert ui.jobs[0]["scrape_tasks"][0]["prompt"] == "Normalized extraction instructions"
            assert ui.jobs[0]["scrape_tasks"][0]["max_pages"] == 7
            assert ui.jobs[0]["scrape_tasks"][0]["password"] == "PRIVATE_PASSWORD"
        else:
            assert ui.jobs[0]["extraction"]["prompt"] == "Normalized extraction instructions"
            assert ui.jobs[0]["params"]["max_pages"] == 7
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
@pytest.mark.parametrize("scenario", ["failure", "questions"])
async def test_failed_or_ambiguous_normalization_blocks_run_and_keeps_original(workbench, scenario):
    async with workbench_page(workbench, scenario) as ui:
        before = await ui.page.locator(ui.field).input_value()
        await ui.page.locator(ui.form).evaluate("form => form.requestSubmit()")
        await ui.page.wait_for_function("document.getElementById('statusText').textContent === 'FAILED'")
        assert not ui.jobs and len(ui.calls) == 1
        assert await ui.page.locator(ui.field).input_value() == before
        assert not await ui.page.locator(ui.submit).is_disabled()
        if scenario == "questions":
            assert "Which prize groups?" in await ui.page.locator("#requestNormalizer").inner_text()
        await ui.page.locator('[data-normalize-toggle]').uncheck()
        await ui.page.locator(ui.form).evaluate("form => form.requestSubmit()")
        await ui.page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
        assert len(ui.jobs) == 1 and len(ui.calls) == 1
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
async def test_restore_and_manual_edits_invalidate_cached_result(workbench):
    async with workbench_page(workbench) as ui:
        page = ui.page
        before = await page.locator(ui.field).input_value()
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').click()
        await page.locator('[data-normalize-restore]').click()
        assert await page.locator(ui.field).input_value() == before
        await page.locator(ui.field).fill("Updated user request")
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').click()
        assert len(ui.calls) == 2
        assert "Updated user request" in str(ui.calls[1])
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
async def test_run_waits_for_apply_and_reuses_review(workbench):
    async with workbench_page(workbench) as ui:
        await ui.page.locator(ui.form).evaluate("form => form.requestSubmit()")
        await ui.page.wait_for_function("document.getElementById('statusText').textContent === 'IDLE'")
        assert not ui.jobs
        assert (await ui.page.locator(ui.field).input_value()).startswith("Original")
        await ui.page.locator('[data-normalize-apply]').click()
        await ui.page.locator(ui.form).evaluate("form => form.requestSubmit()")
        await ui.page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
        assert len(ui.calls) == len(ui.jobs) == 1
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["en", "vi"])
async def test_apply_adds_recommended_skills_and_parameters_to_job(language):
    async with workbench_page("analyst_agent", "recommendations") as ui:
        page = ui.page
        await page.locator(f'[data-language="{language}"]').click()
        before = await page.evaluate("Array.from(selectedSkills)")
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').wait_for()
        assert await page.locator('[data-normalize-skills] li').count() == 2
        assert "slide_deck_builder" not in await page.locator('[data-normalize-skills]').inner_text()
        assert await page.evaluate("Array.from(selectedSkills)") == before
        assert await page.evaluate("configuredScrapeTasks[0].max_pages") == 7
        assert await page.locator('[data-normalize-apply]').inner_text() == ("Áp dụng" if language == "vi" else "Apply")
        await page.locator('[data-normalize-apply]').focus()
        await page.keyboard.press("Enter")
        assert set(await page.evaluate("Array.from(selectedSkills)")) == set(before) | {"slide_deck_builder", "forecast_prediction"}
        assert await page.locator('#scenarioMetric').input_value() == "price_num"
        assert await page.locator('[data-normalize-apply]').is_hidden()
        await page.locator(ui.form).evaluate("form => form.requestSubmit()")
        await page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
        assert len(ui.calls) == len(ui.jobs) == 1
        assert set(ui.jobs[0]["skills"]) == set(before) | {"slide_deck_builder", "forecast_prediction"}
        assert ui.jobs[0]["scenario_metric"] == "price_num"
        assert "csv" in ui.jobs[0]["export_formats"]
        assert ui.jobs[0]["scrape_tasks"][0]["max_pages"] == 12
        assert ui.jobs[0]["scrape_tasks"][0]["max_items"] == 50
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
async def test_restore_after_apply_restores_skills_and_parameters(workbench):
    async with workbench_page(workbench, "recommendations") as ui:
        page = ui.page
        before = await page.evaluate("requestNormalizer.key()")
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').click()
        assert await page.evaluate("requestNormalizer.key()") != before
        await page.locator('[data-normalize-restore]').click()
        assert await page.evaluate("requestNormalizer.key()") == before
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
async def test_apply_does_not_overwrite_edits_after_preview(workbench):
    async with workbench_page(workbench, "recommendations") as ui:
        page = ui.page
        await page.locator('[data-normalize-preview]').click()
        await page.locator('[data-normalize-apply]').wait_for()
        await page.locator(ui.field).fill("Edited after preview")
        await page.locator('[data-normalize-apply]').click()
        assert await page.locator(ui.field).input_value() == "Edited after preview"
        assert not await page.locator('[data-normalize-restore]').is_visible()
        assert await page.locator('[data-normalize-status]').get_attribute('role') == 'alert'
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
async def test_edits_during_ai_call_are_not_overwritten(workbench):
    async with workbench_page(workbench, "stale") as ui:
        await ui.page.locator('[data-normalize-preview]').click()
        await asyncio.wait_for(ui.waiting.wait(), timeout=5)
        await ui.page.locator(ui.field).fill("User edited while AI was running")
        ui.release.set()
        await ui.page.wait_for_function("document.querySelector('[data-normalize-status]').textContent.startsWith('Inputs changed')")
        assert await ui.page.locator(ui.field).input_value() == "User edited while AI was running"
        assert not ui.jobs
        assert not ui.errors


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
async def test_deterministic_modes_skip_ai_even_with_a_connection(workbench):
    async with workbench_page(workbench) as ui:
        mode = "deterministic_only" if workbench == "analyst_agent" else "markdown_only"
        await ui.page.locator('#analysisAdvanced' if workbench == 'analyst_agent' else '#scraperAdvanced').evaluate('details => details.open = true')
        await ui.page.locator(f'[role="radio"][data-value="{mode}"]').click()
        assert await ui.page.locator('[data-normalize-preview]').is_disabled()
        await ui.page.locator(ui.form).evaluate("form => form.requestSubmit()")
        await ui.page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
        assert len(ui.jobs) == 1 and not ui.calls
        assert not ui.errors
