import json
import pytest

from scraper_agent.mcp_server import handle_mcp_request


@pytest.mark.asyncio
async def test_mcp_initialize_and_tools_list():
    init_resp = await handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "web-scraper-agent"

    list_resp = await handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert list_resp is not None
    tool_names = [t["name"] for t in list_resp["result"]["tools"]]
    assert "scrape_web_with_ai" in tool_names
    assert "list_auth_profiles" in tool_names
    assert "delete_auth_profile" in tool_names


@pytest.mark.asyncio
async def test_mcp_list_profiles_call(tmp_path, monkeypatch):
    from scraper_agent.auth.vault import SessionVault
    from scraper_agent.config.settings import Settings

    test_settings = Settings(data_dir=tmp_path / "data", output_dir=tmp_path / "out")
    monkeypatch.setattr("scraper_agent.mcp_server.SessionVault", lambda: SessionVault(settings=test_settings))

    resp = await handle_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_auth_profiles", "arguments": {}},
        }
    )
    assert resp is not None
    text = resp["result"]["content"][0]["text"]
    parsed = json.loads(text)
    assert "profiles" in parsed
