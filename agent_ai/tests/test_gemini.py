import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from agent_ai.api import create_ai_router
from agent_ai.codex import AIConnectionError, CodexAccount
from agent_ai.config import ConnectionPreference, primary_model, save_preference, select_model
from agent_ai.gemini import GeminiAccount, complete_json, profile_home


def configure(fake_gemini, **options):
    binary, path = fake_gemini
    data = json.loads(path.read_text())
    data.update(options)
    path.write_text(json.dumps(data))
    return binary


def cached_session():
    profile = profile_home() / ".gemini"
    profile.mkdir(parents=True, exist_ok=True)
    (profile / "oauth_creds.json").write_text('{"fake":true}')


@pytest.mark.asyncio
async def test_google_login_pending_completion_and_cancellation(fake_gemini):
    configure(fake_gemini, connected=False)
    account = GeminiAccount()
    try:
        assert not (await account.account())["connected"]
        login = await account.login()
        assert login["pending"] and login["url"].startswith("https://accounts.google.com/")
        assert login["browser_opened_by_cli"]
        assert not (await account.account())["connected"]
        await account.cancel_login()
        assert account.process is None and account.login_id is None
        await account.login()
        configure(fake_gemini, connected=True)
        task = account._login_task
        await asyncio.wait_for(task, 3)
        assert account.login_id is None
        assert (await account.account())["connected"]
        assert (await account.models())[0]["id"] == "gemini-test"
    finally:
        await account.close()


@pytest.mark.asyncio
async def test_google_provider_api_status_models_and_primary(fake_gemini):
    cached_session()
    account = GeminiAccount()
    app = FastAPI()
    app.include_router(create_ai_router(CodexAccount(), account))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1)), base_url="http://localhost") as client:
        state = (await client.get("/api/ai/connection?provider=gemini")).json()
        assert state["provider"] == "gemini" and state["connected"]
        assert state["models"][0]["id"] == "gemini-test"
        assert (await client.post("/api/ai/primary", json={"provider": "gemini", "model": "unknown"})).status_code == 422
        assert (await client.post("/api/ai/primary", json={"provider": "gemini", "model": "gemini-test"})).status_code == 200
        assert primary_model() == "antigravity/gemini-test"
        assert select_model("codex/stale", None) == "antigravity/gemini-test"
        assert select_model("gemini/stale-api", None) == "antigravity/gemini-test"
        assert (await client.get("/api/ai/connection")).json()["provider"] == "gemini"
    await account.close()


@pytest.mark.asyncio
async def test_gemini_json_usage_and_no_api_keys_or_host_tools(fake_gemini, monkeypatch):
    binary = configure(fake_gemini, tool_attempt=True)
    cached_session()
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET")
    monkeypatch.setenv("OPENAI_API_KEY", "SECRET")
    result = await complete_json("antigravity/gemini-test", [{"role": "system", "content": "Extract titles"}, {"role": "user", "content": "Example"}])
    assert result.data == {"items": [{"title": "Google example"}]}
    assert (result.prompt_tokens, result.completion_tokens) == (13, 7)
    observed = json.loads(binary.with_suffix(".observed").read_text())
    assert "GEMINI_API_KEY" not in observed["env"] and "OPENAI_API_KEY" not in observed["env"]
    assert "--yolo" not in observed["args"]
    assert observed["permission"]["result"]["outcome"]["outcome"] == "cancelled"
    assert observed["file_access"]["error"]["code"] == -32601


@pytest.mark.asyncio
@pytest.mark.parametrize("options,pattern", [
    ({"fail_auth": "invalid credentials SECRET"}, "sign-in"),
    ({"raw": "not-json SECRET"}, "JSON format"),
    ({"error": "429 RESOURCE_EXHAUSTED SECRET"}, "usage limit"),
    ({"oversize": True}, "output limit"),
])
async def test_gemini_failures_are_safe(fake_gemini, options, pattern):
    configure(fake_gemini, **options)
    cached_session()
    with pytest.raises(AIConnectionError, match=pattern) as error:
        await complete_json("antigravity/auto", [{"role": "user", "content": "Example"}])
    assert "SECRET" not in str(error.value)


@pytest.mark.asyncio
async def test_gemini_timeout_cancellation_and_profile_lock_release(fake_gemini):
    binary = configure(fake_gemini, sleep=True)
    cached_session()
    with pytest.raises(AIConnectionError, match="timeout"):
        await complete_json("antigravity/auto", [{"role": "user", "content": "Example"}], timeout_s=1)
    with pytest.raises(ProcessLookupError):
        os.kill(int(binary.with_suffix(".pid").read_text()), 0)
    task = asyncio.create_task(complete_json("antigravity/auto", [{"role": "user", "content": "Example"}]))
    await asyncio.sleep(.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    configure(fake_gemini, sleep=False)
    assert (await complete_json("antigravity/auto", [{"role": "user", "content": "Retry"}])).data


@pytest.mark.asyncio
async def test_both_agent_clients_use_gemini_without_keys(fake_gemini, monkeypatch):
    from analyst_agent.config.settings import AnalystSettings
    from analyst_agent.specialists.llm_client import AnalystLLMClient
    from scraper_agent.config.settings import Settings
    from scraper_agent.extractor.llm_extractor import LLMExtractor
    cached_session()
    save_preference(ConnectionPreference(provider="gemini"))
    async def forbidden_api(**kwargs):
        pytest.fail("Gemini account calls must not call LiteLLM")
    monkeypatch.setattr("litellm.acompletion", forbidden_api)
    analyst = AnalystLLMClient(model="codex/stale", settings=AnalystSettings(_env_file=None))
    scraper = LLMExtractor(model="gemini/stale", settings=Settings(_env_file=None))
    assert analyst.model == scraper._model == "antigravity/auto"
    assert (await analyst.complete_json("Return JSON", "Example")).data["items"]
    assert (await scraper.extract("Example", "Extract titles", "https://example.com")).items
