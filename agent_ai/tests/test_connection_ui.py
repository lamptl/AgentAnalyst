"""Exercise the real shared connection component inside both workbenches."""
from pathlib import Path

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
@pytest.mark.parametrize("provider", ["codex", "gemini"])
async def test_connect_choose_model_and_run_without_api_key(workbench, provider, tmp_path):
    playwright = pytest.importorskip("playwright.async_api")
    root = Path(__file__).resolve().parents[2]
    html = (root / workbench / workbench / "web/index.html").read_text()
    assets = root / "agent_ai/agent_ai/web"
    primary, posts, logins, errors = {"provider": "legacy", "model": None}, [], [], []
    connected = False
    prefix = "antigravity" if provider == "gemini" else "codex"
    label, signin = ("Gemini", "Google") if provider == "gemini" else ("Codex", "ChatGPT")
    model_id = prefix + "/test-model"
    defaults = lambda: {"has_llm_key": primary["provider"] == provider, "available_models": [model_id] if primary["provider"] == provider else [],
                        "default_model": model_id if primary["provider"] == provider else "", "skills": [], "available_scrape_jobs": []}
    async with playwright.async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1280, "height": 900})
            page.on("pageerror", lambda failure: errors.append(str(failure)))
            await page.add_init_script("window.open=(url)=>{window.__loginURL=url;}; window.WebSocket=class{close(){}};")
            async def route(route):
                nonlocal connected
                request, path = route.request, route.request.url.split("http://127.0.0.1")[-1]
                if path == "/":
                    await route.fulfill(body=html, content_type="text/html")
                elif path.startswith("/api/ai/assets/"):
                    name = path.rsplit("/", 1)[-1]
                    await route.fulfill(body=(assets / name).read_text(), content_type="text/css" if name.endswith("css") else "application/javascript")
                elif path.startswith("/api/ai/connection"):
                    selected = "gemini" if "provider=gemini" in path else "codex"
                    await route.fulfill(json={"primary": primary, "connected": connected, "installed": True,
                        "provider": selected, "models": [{"id": "test-model", "name": '<img src=x onerror="window.__pwned=1">'}] if connected else [], "pending": False})
                elif path == "/api/ai/login":
                    logins.append(request.post_data_json["provider"])
                    connected = True
                    await route.fulfill(json={"url": "https://accounts.google.com/o/oauth2/v2/auth?state=test" if provider == "gemini" else "https://auth.openai.com/authorize?state=test", "pending": True})
                elif path == "/api/ai/primary":
                    primary.update(request.post_data_json)
                    await route.fulfill(json={"saved": True, "primary": primary})
                elif path == "/api/config/defaults":
                    await route.fulfill(json=defaults())
                elif path == "/api/ai/normalize":
                    value = request.post_data_json
                    await route.fulfill(json={"normalized_goal": value["goal"],
                        "normalized_extraction_prompts": value["extraction_prompts"],
                        "assumptions": [], "warnings": [], "questions": [], "ready": True,
                        "model": model_id})
                elif path == "/api/jobs" and request.method == "POST":
                    posts.append(request.post_data_json)
                    await route.fulfill(json={"job_id": "test-ai-job"})
                elif path == "/api/jobs":
                    await route.fulfill(json={"jobs": []})
                else:
                    await route.fulfill(body="", content_type="application/javascript")
            await page.route("**/*", route)
            await page.goto("http://127.0.0.1/")
            await page.add_style_tag(content=".hidden{display:none}")
            await page.get_by_role("button", name="AI Connection", exact=True).click()
            dialog = page.get_by_role("dialog", name="AI Connection")
            await dialog.get_by_text("Sign in with ChatGPT to connect Codex.").wait_for()
            if provider == "gemini":
                await dialog.get_by_role("button", name="Gemini / Google", exact=True).click()
                await dialog.get_by_text("Sign in with Google to connect Gemini.").wait_for()
            assert await dialog.get_by_role("button", name="Use as primary AI").is_disabled()
            await dialog.get_by_role("button", name="Sign in with " + signin, exact=True).click()
            await dialog.get_by_text("Connected to " + label + ".", exact=True).wait_for()
            assert logins == [provider]
            assert (await page.evaluate("window.__loginURL")).startswith("https://accounts.google.com/" if provider == "gemini" else "https://auth.openai.com/")
            assert await dialog.locator("img").count() == 0
            await dialog.screenshot(path=str(tmp_path / "connection.png"))
            await page.locator("#aiConnectionModel").select_option("test-model")
            await dialog.get_by_role("button", name="Use as primary AI").click()
            await dialog.get_by_text(label + " is now the primary AI for Scraper and Analyst.").wait_for()
            await dialog.get_by_role("button", name="Close AI Connection").click()
            assert primary == {"provider": provider, "model": "test-model"}
            if workbench == "analyst_agent":
                await page.wait_for_function("model => document.getElementById('llmModelSelect').value===model", arg=model_id)
                await page.locator('[data-input-tab="paneScraperOut"]').click()
                await page.locator('#sourcePaths').evaluate('details => details.open = true')
                await page.locator('#goal').fill('Summarize the dataset and create a report.')
                await page.locator("#dataSources").fill("/tmp/sample.json")
                await page.locator('[data-normalize-preview]').click()
                await page.locator('[data-normalize-apply]').click()
                await page.locator("#analystForm").evaluate("form=>form.requestSubmit()")
                await page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
                assert posts[0]["llm_model"] == model_id
            else:
                await page.wait_for_function("model => document.getElementById('llmModel').value===model", arg=model_id)
                await page.locator("#urls").fill("https://example.com")
                await page.locator('[data-normalize-preview]').click()
                await page.locator('[data-normalize-apply]').click()
                await page.locator("#crawlForm").evaluate("form=>form.requestSubmit()")
                await page.wait_for_function("document.getElementById('statusText').textContent === 'RUNNING'")
                assert posts[0]["extraction"]["llm_model"] == model_id
            assert not errors
            assert await page.evaluate("window.__pwned") is None
            await page.set_viewport_size({"width": 360, "height": 740})
            await page.get_by_role("button", name="AI Connection", exact=True).evaluate("button=>button.click()")
            bounds = await dialog.bounding_box()
            assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= 360
            await page.keyboard.press("Escape")
            assert not await dialog.is_visible()
        finally:
            await browser.close()
