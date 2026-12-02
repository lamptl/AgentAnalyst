"""The workbench must review a diff and require a human confirmation before Apply."""
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_repair_review_confirmation_and_exact_revision():
    playwright = pytest.importorskip("playwright.async_api")
    html = (Path(__file__).parents[1] / "analyst_agent/web/index.html").read_text()
    revision = "a" * 64
    draft_id = "repair_" + "b" * 24
    requests, applies, errors = [], [], []
    diff = 'diff --git a/bug.py b/bug.py\n+ </pre><img src=x onerror="window.__pwned=1">'
    skill = {"skill_id": "isolated_bugfix", "name": "Isolated Bug Repair & Reviewed Apply", "category": "engineering", "description": "Prepare a separate repair draft."}
    report_skill = {"skill_id": "isolated_bugfix", "skill_name": skill["name"], "category": "engineering", "summary": "Ready for review", "markdown_content": "Original unchanged", "structured_data": {"draft_id": draft_id}}
    async with playwright.async_playwright() as manager:
        browser = await manager.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.add_init_script("""window.WebSocket = class {
                constructor(){window.__socket=this;} close(){}
                emit(data){this.onmessage({data:JSON.stringify(data)});}
            };""")
            async def route(request):
                url = request.request.url
                if url == "http://127.0.0.1/workbench":
                    await request.fulfill(body=html, content_type="text/html")
                elif "/api/ai/assets/" in url:
                    name = url.rsplit("/", 1)[-1]
                    asset = Path(__file__).resolve().parents[2] / "agent_ai/agent_ai/web" / name
                    await request.fulfill(body=asset.read_text(), content_type="text/css" if name.endswith("css") else "application/javascript")
                elif url.endswith("/api/config/defaults"):
                    await request.fulfill(json={"has_llm_key": False, "skills": [skill], "available_models": [], "available_scrape_jobs": []})
                elif url.endswith("/api/jobs"):
                    if request.request.method == "POST":
                        requests.append(request.request.post_data_json)
                        await request.fulfill(json={"job_id": "analysis_repair_test"})
                    else:
                        await request.fulfill(json={"jobs": []})
                elif url.endswith("/api/remediations/" + draft_id):
                    await request.fulfill(json={"draft_id": draft_id, "status": "ready", "project": "/tmp/reference-project", "revision": revision, "diff": diff, "tests": []})
                elif url.endswith("/api/remediations/" + draft_id + "/apply"):
                    applies.append(request.request.post_data_json)
                    await request.fulfill(json={"status": "applied", "message": "Applied as uncommitted working-tree changes."})
                else:
                    await request.fulfill(body="", content_type="application/javascript")
            await page.route("**/*", route)
            await page.goto("http://127.0.0.1/workbench")
            await page.add_style_tag(content=".hidden{display:none}")
            await page.locator('#analysisTools').evaluate('details => details.open = true')
            await page.locator('#analysisAdvanced').evaluate('details => details.open = true')
            await page.locator('[data-input-tab="paneScraperOut"]').click()
            await page.locator('#sourcePaths').evaluate('details => details.open = true')
            await page.locator('#goal').fill('Investigate these errors and prepare a repair draft.')
            await page.locator("#selectAllSkillsBtn").click()
            assert not await page.locator("#repairOptions").is_visible()
            await page.locator(".skill-card").click()
            assert await page.locator("#repairOptions").is_visible()
            await page.locator("#dataSources").fill("/tmp/bugs.json")
            await page.locator("#refProjectPath").fill("/tmp/reference-project")
            await page.locator("#repairTestCommands").fill("python -m pytest -q")
            await page.locator("#analystForm").evaluate("form => form.requestSubmit()")
            await page.wait_for_function("window.__socket !== undefined")
            assert requests[0]["remediation"] == {"max_groups": 3, "test_commands": ["python -m pytest -q"]}
            await page.evaluate("report => window.__socket.emit({type:'completed',status:'completed_with_warnings',report})",
                                {"skill_results": {"isolated_bugfix": report_skill}})
            await page.get_by_role("button", name="Review repair diff and tests").click()
            apply = page.get_by_role("button", name="Apply reviewed patch to project")
            await apply.wait_for()
            assert not applies
            assert diff in await page.locator("#skillDetailView").inner_text()
            assert await page.locator("#skillDetailView img").count() == 0
            assert await page.evaluate("window.__pwned") is None
            page.once("dialog", lambda dialog: dialog.dismiss())
            await apply.click()
            assert not applies
            page.once("dialog", lambda dialog: dialog.accept())
            await apply.click()
            await page.get_by_role("button", name="Patch applied").wait_for()
            assert applies == [{"confirm": True, "revision": revision}]
            assert await page.get_by_role("button", name="Patch applied").is_disabled()
            assert errors == []
        finally:
            await browser.close()
