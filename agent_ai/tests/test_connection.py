import asyncio
import json
import os
import time
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from agent_ai.api import create_ai_router
from agent_ai.codex import AIConnectionError, CodexAccount, complete_json
from agent_ai.config import ConnectionPreference, config_dir, primary_model, read_preference, save_preference


def configure_fake(fake_codex, **options):
    binary, state = fake_codex
    data = json.loads(state.read_text())
    data.update(options)
    state.write_text(json.dumps(data))
    return binary


def test_shared_preferences_override_keys_and_reload_without_restart():
    from analyst_agent.config.settings import AnalystSettings
    from scraper_agent.config.settings import Settings
    analyst = AnalystSettings(_env_file=None, OPENAI_API_KEY="test-api-key")
    scraper = Settings(_env_file=None, OPENAI_API_KEY="test-api-key")
    save_preference(ConnectionPreference(provider="codex", model="test-model"))
    for settings in (analyst, scraper):
        assert settings.resolve_default_model() == "codex/test-model"
        assert settings.has_llm_credentials()
        assert settings.resolve_available_models() == ["codex/test-model"]
    save_preference(ConnectionPreference(provider="none"))
    for settings in (analyst, scraper):
        assert settings.resolve_default_model() is None
        assert not settings.has_llm_credentials()
    save_preference(ConnectionPreference(provider="legacy"))
    assert analyst.resolve_default_model().startswith("openai/")
    assert scraper.resolve_default_model().startswith("openai/")
    assert (config_dir() / "connection.json").stat().st_mode & 0o077 == 0


def test_damaged_preferences_do_not_enable_paid_fallback():
    save_preference(ConnectionPreference(provider="codex"))
    (config_dir() / "connection.json").write_text('{"broken": true}')
    assert read_preference().provider == "none"
    assert primary_model() is None


@pytest.mark.asyncio
async def test_app_server_account_models_login_and_cancel(fake_codex):
    account = CodexAccount()
    try:
        state = await account.account()
        assert state == {"connected": True, "auth_type": "chatgpt", "plan": "plus"}
        assert (await account.models())[0]["id"] == "test-model"
        states = await asyncio.gather(*(account.account() for _ in range(3)))
        assert all(state["connected"] for state in states)
        login = await account.login()
        assert login["url"].startswith("https://auth.openai.com/")
        assert (await account.login()) == login
        await account.cancel_login()
        assert account.login_id is None
    finally:
        await account.close()
    assert account.process is None


@pytest.mark.asyncio
async def test_login_rejects_untrusted_redirect(fake_codex):
    configure_fake(fake_codex, login_url="https://evil.invalid/auth")
    account = CodexAccount()
    try:
        with pytest.raises(AIConnectionError, match="unexpected sign-in"):
            await account.login()
    finally:
        await account.close()


@pytest.mark.asyncio
async def test_primary_selection_validation_and_local_only(fake_codex):
    app, account = FastAPI(), CodexAccount()
    app.include_router(create_ai_router(account))
    try:
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            response = await client.get("/api/ai/connection")
            assert response.json()["connected"]
            assert "NEVER_EXPOSE" not in response.text
            assert (await client.post("/api/ai/primary", json={"provider": "codex", "model": "unknown"})).status_code == 422
            assert (await client.post("/api/ai/primary", json={"provider": "codex", "model": "test-model"})).status_code == 200
            assert primary_model() == "codex/test-model"
            assert (await client.post("/api/ai/primary", json={"provider": "codex", "model": "$(bad)"})).status_code == 422
            assert (await client.post("/api/ai/primary", json={"provider": "claude"})).status_code == 422
            assert (await client.get("/api/ai/assets/connection.js")).status_code == 200
            assert (await client.get("/api/ai/assets/secret.json")).status_code == 404
            assert (await client.post("/api/ai/primary", json={"provider": "none"})).status_code == 200
            assert (await account.account())["connected"], "Disabling the workbench must not sign out the user's CLI"
        remote = httpx.ASGITransport(app=app, client=("198.51.100.1", 1234))
        async with httpx.AsyncClient(transport=remote, base_url="http://localhost") as client:
            assert (await client.get("/api/ai/connection")).status_code == 403
            assert (await client.post("/api/ai/login", json={})).status_code == 403
    finally:
        await account.close()


@pytest.mark.asyncio
async def test_cannot_select_logged_out_account(fake_codex):
    configure_fake(fake_codex, connected=False)
    app, account = FastAPI(), CodexAccount()
    app.include_router(create_ai_router(account))
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 1)), base_url="http://localhost") as client:
            response = await client.post("/api/ai/primary", json={"provider": "codex"})
            assert response.status_code == 409
            assert read_preference().provider == "legacy"
    finally:
        await account.close()


@pytest.mark.asyncio
async def test_json_inference_and_no_api_secrets_or_tools(fake_codex, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "SECRET_OPENAI")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "SECRET_CLAUDE")
    result = await complete_json("codex/test-model", [{"role": "user", "content": "Extract titles"}])
    assert result.data == {"items": [{"title": "Example"}]}
    assert (result.prompt_tokens, result.completion_tokens) == (20, 5)
    observed = json.loads(fake_codex[0].with_suffix(".observed").read_text())
    assert "OPENAI_API_KEY" not in observed["env"]
    assert "ANTHROPIC_API_KEY" not in observed["env"]
    args = observed["args"]
    assert "--ignore-user-config" in args and "--ephemeral" in args
    assert "features.shell_tool=false" in args and "features.code_mode=false" in args
    assert args[args.index("--model") + 1] == "test-model"
    assert 'default_permissions="agent_json"' in args
    assert "permissions.agent_json.network.enabled=false" in args
    filesystem = next(arg for arg in args if arg.startswith("permissions.agent_json.filesystem="))
    assert '"/" = "deny"' in filesystem and '"read"' in filesystem
    assert not any("bypass" in arg for arg in args)


@pytest.mark.asyncio
@pytest.mark.parametrize("options,pattern", [
    ({"connected": False}, "Sign in"),
    ({"auth_type": "apiKey"}, "Sign in"),
    ({"raw": "bad-json SECRET"}, "JSON format"),
    ({"error": "429 quota exceeded SECRET"}, "usage limit"),
    ({"oversize": True}, "output limit"),
])
async def test_failures_are_safe_and_do_not_fall_back(fake_codex, options, pattern):
    configure_fake(fake_codex, **options)
    with pytest.raises(AIConnectionError, match=pattern) as error:
        await complete_json("codex/auto", [{"role": "user", "content": "hello"}])
    assert "SECRET" not in str(error.value)


@pytest.mark.asyncio
async def test_timeout_and_cancellation_stop_the_child(fake_codex):
    binary = configure_fake(fake_codex, no_stdin=True)
    started = time.monotonic()
    with pytest.raises(AIConnectionError, match="timeout"):
        await complete_json("codex/auto", [{"role": "user", "content": "X" * 1024 * 1024}], timeout_s=1)
    assert time.monotonic() - started < 6
    with pytest.raises(ProcessLookupError):
        os.kill(int(binary.with_suffix('.pid').read_text()), 0)
    task = asyncio.create_task(complete_json("codex/auto", [{"role": "user", "content": "hello"}]))
    await asyncio.sleep(.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(int(binary.with_suffix('.pid').read_text()), 0)


@pytest.mark.asyncio
async def test_both_clients_use_saved_account_without_keys(fake_codex, monkeypatch):
    from analyst_agent.config.settings import AnalystSettings
    from analyst_agent.specialists.llm_client import AnalystLLMClient
    from scraper_agent.config.settings import Settings
    from scraper_agent.extractor.llm_extractor import LLMExtractor
    save_preference(ConnectionPreference(provider="codex", model="test-model"))
    async def forbidden_api(**kwargs):
        pytest.fail("Account-backed tasks must not call LiteLLM")
    monkeypatch.setattr("litellm.acompletion", forbidden_api)
    analyst = AnalystLLMClient(settings=AnalystSettings(_env_file=None))
    response = await analyst.complete_json("Return JSON", "Extract titles")
    assert response.data["items"][0]["title"] == "Example"
    scraper = LLMExtractor(settings=Settings(_env_file=None))
    extracted = await scraper.extract("Example", "Extract titles", "https://example.com")
    assert extracted.items == [{"title": "Example"}]
    assert extracted.prompt_tokens == 20 and extracted.cost_usd == 0


@pytest.mark.asyncio
async def test_primary_account_overrides_stale_api_selection_and_disable_blocks_calls(fake_codex, monkeypatch):
    from analyst_agent.config.settings import AnalystSettings
    from analyst_agent.specialists.llm_client import AnalystLLMClient
    from scraper_agent.config.settings import Settings
    from scraper_agent.extractor.llm_extractor import LLMExtractor
    save_preference(ConnectionPreference(provider="codex", model="test-model"))
    analyst = AnalystLLMClient(model="openai/stale-model", settings=AnalystSettings(_env_file=None))
    scraper = LLMExtractor(model="gemini/stale-model", settings=Settings(_env_file=None))
    assert analyst.model == scraper._model == "codex/test-model"
    async def forbidden_call(*args, **kwargs):
        pytest.fail("A disabled connection must not invoke a model")
    monkeypatch.setattr("agent_ai.codex.complete_json", forbidden_call)
    save_preference(ConnectionPreference(provider="none"))
    with pytest.raises(AIConnectionError, match="disabled"):
        await analyst.complete_json("system", "user")
    with pytest.raises(AIConnectionError, match="disabled"):
        await scraper._acompletion_with_retry(messages=[])
    assert not analyst._settings.has_llm_credentials("codex/test-model")
    assert not scraper._settings.has_llm_credentials("openai/stale-model")


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst", "scraper"])
@pytest.mark.parametrize("provider", ["codex", "gemini"])
async def test_remote_job_cannot_borrow_host_account_via_stale_model(workbench, provider, tmp_path, monkeypatch):
    from pydantic import SecretStr
    if workbench == "analyst":
        from analyst_agent import api
        payload = {"data_sources": ["/tmp/unused.json"], "llm_model": "openai/stale-model"}
    else:
        from scraper_agent import api
        payload = {"urls": ["https://example.com"], "extraction": {"llm_model": "openai/stale-model"}}
    monkeypatch.setattr(api, "settings", api.settings.model_copy(update={
        "api_token": SecretStr("test-workbench-token"), "data_dir": tmp_path / "state",
    }))
    save_preference(ConnectionPreference(provider=provider))
    transport = httpx.ASGITransport(app=api.app, client=("198.51.100.1", 1234))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost",
                                headers={"Authorization": "Bearer test-workbench-token"}) as client:
        response = await client.post("/api/jobs", json=payload)
        assert response.status_code == 403, response.text
        assert "local workbench" in response.json()["detail"]


@pytest.mark.parametrize("workbench", ["analyst", "scraper"])
def test_models_cli_uses_the_selected_connection_without_api_keys(workbench, monkeypatch):
    from typer.testing import CliRunner
    if workbench == "analyst":
        from analyst_agent.cli import app
        from analyst_agent.config.settings import AnalystSettings as Settings
    else:
        from scraper_agent.cli import app
        from scraper_agent.config.settings import Settings
    async def models(self):
        return ["codex/test-model"]
    monkeypatch.setattr(Settings, "fetch_live_models", models)
    save_preference(ConnectionPreference(provider="codex"))
    result = CliRunner().invoke(app, ["models"])
    assert result.exit_code == 0, result.output
    assert "codex/test-model" in result.output
