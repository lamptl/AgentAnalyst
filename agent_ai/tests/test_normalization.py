import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from agent_ai import normalization
from agent_ai.api import create_ai_router
from agent_ai.codex import CodexAccount
from agent_ai.config import ConnectionPreference, primary_model, save_preference


def request_data(**updates):
    return {"workbench": "analyst", "goal": "Thống kê đuôi 2 số trong hai tháng",
            "extraction_prompts": ["Lấy kết quả Bến Tre"], "urls": ["https://xskt.vn/"],
            "timezone": "Asia/Ho_Chi_Minh", "reference_date": "2026-12-01", **updates}


def result_data(**updates):
    return {"normalized_goal": "Thống kê đuôi 2 số; phân biệt tần suất với xác suất kỳ tới.",
            "normalized_extraction_prompts": ["Lấy kết quả Bến Tre, giữ nguyên số 0 đầu và URL nguồn."],
            "assumptions": ["Hai tháng được hiểu là hai tháng lịch gần nhất đã kết thúc."],
            "warnings": [], "questions": [], **updates}


def make_app(default_model=None):
    app = FastAPI()
    settings = SimpleNamespace(resolve_default_model=lambda: primary_model() or default_model)
    app.include_router(create_ai_router(CodexAccount(), settings_provider=lambda: settings))
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("workbench", ["analyst_agent", "scraper_agent"])
@pytest.mark.parametrize("provider,prefix", [("codex", "codex"), ("gemini", "antigravity")])
async def test_actual_workbenches_normalize_with_selected_account(workbench, provider, prefix, monkeypatch):
    from importlib import import_module
    api = import_module(workbench + ".api")
    save_preference(ConnectionPreference(provider=provider, model="selected-model"))
    complete = AsyncMock(return_value=SimpleNamespace(data=result_data(), prompt_tokens=20, completion_tokens=15))
    monkeypatch.setattr(normalization.runtime, "complete_json", complete)
    jobs_before = list(api.JOBS)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://127.0.0.1") as client:
        await client.get("/")
        response = await client.post("/api/ai/normalize", json=request_data(model="openai/stale-model"))
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["model"] == prefix + "/selected-model"
        assert result["original_goal"] == request_data()["goal"]
        assert result["ready"] is True
        assert result["usage"] == {"prompt_tokens": 20, "completion_tokens": 15, "cost_usd": None}
    assert list(api.JOBS) == jobs_before
    model, messages = complete.call_args.args
    assert model == prefix + "/selected-model"
    context = json.loads(messages[1]["content"])
    assert context["timezone"] == "Asia/Ho_Chi_Minh" and context["reference_date"] == "2026-12-01"
    assert context["extraction_prompts"] == request_data()["extraction_prompts"]
    assert "password" not in context


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["none", "legacy"])
async def test_disconnected_or_disabled_ai_does_not_make_a_call(provider, monkeypatch):
    save_preference(ConnectionPreference(provider=provider))
    complete = AsyncMock()
    monkeypatch.setattr(normalization.runtime, "complete_json", complete)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://127.0.0.1") as client:
        response = await client.post("/api/ai/normalize", json=request_data())
        assert response.status_code == 503
    complete.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [
    result_data(normalized_extraction_prompts=[]),
    result_data(normalized_goal=""),
    result_data(permissions={"shell": True}),
    {"items": []},
])
async def test_malformed_output_is_rejected_without_leaking_provider_text(data, monkeypatch):
    save_preference(ConnectionPreference(provider="codex"))
    monkeypatch.setattr(normalization.runtime, "complete_json", AsyncMock(
        return_value=SimpleNamespace(data=data, prompt_tokens=0, completion_tokens=0)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://127.0.0.1") as client:
        response = await client.post("/api/ai/normalize", json=request_data())
        assert response.status_code == 502
        assert "unchanged" in response.json()["detail"]


@pytest.mark.asyncio
async def test_critical_questions_mark_the_request_not_ready(monkeypatch):
    save_preference(ConnectionPreference(provider="gemini"))
    data = result_data(questions=["Bạn muốn tất cả các giải hay chỉ giải đặc biệt?"])
    monkeypatch.setattr(normalization.runtime, "complete_json", AsyncMock(
        return_value=SimpleNamespace(data=data, prompt_tokens=1, completion_tokens=1)))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://127.0.0.1") as client:
        result = (await client.post("/api/ai/normalize", json=request_data())).json()
    assert result["ready"] is False
    assert result["questions"] == data["questions"]
    assert result["original_extraction_prompts"] == request_data()["extraction_prompts"]


@pytest.mark.asyncio
async def test_remote_caller_cannot_use_host_ai(monkeypatch):
    complete = AsyncMock()
    monkeypatch.setattr(normalization.runtime, "complete_json", complete)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app(), client=("198.51.100.1", 1)),
                                 base_url="http://localhost") as client:
        assert (await client.post("/api/ai/normalize", json=request_data())).status_code == 403
        # Static scripts contain no account data and must load for remote
        # workbenches too, behind the host's existing authentication middleware.
        assert (await client.get("/api/ai/assets/normalization.js")).status_code == 200
        assert (await client.get("/api/ai/assets/connection.js")).status_code == 200
    complete.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("updates", [{"timezone": "Not/AZone"}, {"password": "private"},
                                      {"goal": " "}, {"extraction_prompts": ["x" * 16001]}])
async def test_invalid_input_is_rejected_before_ai(updates, monkeypatch):
    complete = AsyncMock()
    monkeypatch.setattr(normalization.runtime, "complete_json", complete)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://127.0.0.1") as client:
        assert (await client.post("/api/ai/normalize", json=request_data(**updates))).status_code == 422
    complete.assert_not_awaited()


@pytest.mark.asyncio
async def test_api_model_is_exact_and_failures_do_not_fall_back(monkeypatch):
    import litellm
    save_preference(ConnectionPreference(provider="legacy"))
    complete = AsyncMock(return_value=SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result_data())))],
        usage=SimpleNamespace(prompt_tokens=4, completion_tokens=6)))
    monkeypatch.setattr(litellm, "acompletion", complete)
    monkeypatch.setattr(litellm, "completion_cost", lambda **kwargs: .001)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app("openai/test-model")),
                                 base_url="http://127.0.0.1") as client:
        response = await client.post("/api/ai/normalize", json=request_data())
        assert response.status_code == 200
        assert response.json()["usage"]["cost_usd"] == .001
        assert complete.call_args.kwargs["model"] == "openai/test-model"
        complete.reset_mock(side_effect=True)
        complete.side_effect = RuntimeError("429 PRIVATE_PROVIDER_DETAILS")
        response = await client.post("/api/ai/normalize", json=request_data())
        assert response.status_code == 503
        assert "PRIVATE_PROVIDER_DETAILS" not in response.text
        assert complete.await_count == 1


@pytest.mark.asyncio
async def test_normalization_filters_recommended_skills_and_auto_adds_forecast_for_metric(monkeypatch):
    save_preference(ConnectionPreference(provider="codex"))
    data = result_data(
        recommended_skills=["executive_report", "slide_deck_builder", "unknown_skill", "isolated_bugfix", "slide_deck_builder"],
        recommended_params={"scenario_metric": "price_num", "export_formats": ["html", "csv"], "max_pages": 5},
    )
    monkeypatch.setattr(
        normalization.runtime,
        "complete_json",
        AsyncMock(return_value=SimpleNamespace(data=data, prompt_tokens=10, completion_tokens=10)),
    )
    req = request_data(
        selected_skills=["executive_report"],
        available_skills=["executive_report", "slide_deck_builder", "forecast_prediction", "isolated_bugfix"],
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=make_app()), base_url="http://127.0.0.1") as client:
        resp = await client.post("/api/ai/normalize", json=req)
        assert resp.status_code == 200, resp.text
        body = resp.json()
    # Unknown skill & unrequested isolated_bugfix filtered out; forecast_prediction auto-added for scenario_metric
    assert body["recommended_skills"] == ["slide_deck_builder", "forecast_prediction"]
    assert body["recommended_params"] == {
        "scenario_metric": "price_num",
        "export_formats": ["html", "csv"],
        "max_pages": 5,
        "max_items": None,
    }


@pytest.mark.parametrize("workbench", ["analyst", "scraper"])
def test_no_skills_recommended_when_catalog_is_empty(workbench):
    request = normalization.NormalizationRequest(**request_data(workbench=workbench))
    result = normalization.NormalizedPrompts(**result_data(
        recommended_skills=["slide_deck_builder", "unknown_skill"],
        recommended_params={"scenario_metric": "price_num"},
    ))
    assert normalization._filter_recommendations(request, result).recommended_skills == []
