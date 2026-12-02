import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from scraper_agent import cli
from scraper_agent.config.settings import Settings


@pytest.fixture
def server_setup(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "state",
        output_dir=tmp_path / "outputs",
    )
    # Exercise the real settings getter: this catches missing module imports.
    cli.get_settings.cache_clear()
    monkeypatch.setenv("SCRAPER_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("SCRAPER_OUTPUT_DIR", str(settings.output_dir))
    server = Mock()
    monkeypatch.setattr(cli.uvicorn, "run", server)
    yield server
    cli.get_settings.cache_clear()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_serve_starts_local_workbench(server_setup, host):
    result = CliRunner().invoke(cli.app, ["serve", "--host", host, "--port", "8012"])
    assert result.exit_code == 0, result.output
    server_setup.assert_called_once_with(
        "scraper_agent.api:app", host=host, port=8012, reload=False
    )


def test_serve_rejects_remote_binding_without_credentials(server_setup):
    result = CliRunner().invoke(cli.app, ["serve", "--host", "0.0.0.0"])
    assert result.exit_code != 0
    assert "SCRAPER_API_TOKEN" in result.output
    server_setup.assert_not_called()


def test_serve_allows_remote_binding_with_credentials(server_setup, monkeypatch):
    monkeypatch.setenv("SCRAPER_API_TOKEN", "test-only-server-token")
    result = CliRunner().invoke(cli.app, ["serve", "--host", "0.0.0.0"])
    assert result.exit_code == 0, result.output
    server_setup.assert_called_once_with(
        "scraper_agent.api:app", host="0.0.0.0", port=8000, reload=False
    )


@pytest.mark.parametrize("host, browser_host", [
    ("127.0.0.1", "127.0.0.1"),
    ("0.0.0.0", "127.0.0.1"),
    ("::", "[::1]"),
])
def test_serve_opens_browser_after_server_startup(server_setup, monkeypatch, host, browser_host):
    monkeypatch.setenv("SCRAPER_API_TOKEN", "test-only-server-token")
    events = []

    async def startup(server, sockets=None):
        events.append("starting")
        await asyncio.sleep(0)
        server.started = True
        events.append("ready")

    monkeypatch.setattr(cli.uvicorn.Server, "startup", startup)
    monkeypatch.setattr(cli.uvicorn.Server, "run", lambda server: asyncio.run(server.startup()))
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: events.append(url))
    result = CliRunner().invoke(cli.app, ["serve", "--open", "--host", host, "--port", "8012"])
    assert result.exit_code == 0, result.output
    assert events == ["starting", "ready", f"http://{browser_host}:8012"]


def test_serve_does_not_open_browser_if_startup_fails(server_setup, monkeypatch):
    async def startup(server, sockets=None):
        raise RuntimeError("Server startup failed")

    opener = Mock()
    monkeypatch.setattr(cli.uvicorn.Server, "startup", startup)
    monkeypatch.setattr(cli.uvicorn.Server, "run", lambda server: asyncio.run(server.startup()))
    monkeypatch.setattr(cli.webbrowser, "open", opener)
    result = CliRunner().invoke(cli.app, ["serve", "--open"])
    assert result.exit_code != 0
    opener.assert_not_called()


def test_serve_no_open_overrides_launcher_default(server_setup, monkeypatch):
    opener = Mock()
    monkeypatch.setattr(cli.webbrowser, "open", opener)
    result = CliRunner().invoke(cli.app, ["serve", "--open", "--no-open"])
    assert result.exit_code == 0, result.output
    opener.assert_not_called()
    server_setup.assert_called_once_with(
        "scraper_agent.api:app", host="127.0.0.1", port=8000, reload=False
    )


@pytest.mark.parametrize("arguments, forwarded", [
    ([], ["serve", "--open"]),
    (["serve", "--port", "8080"], ["serve", "--open", "--port", "8080"]),
    (["serve", "--no-open"], ["serve", "--open", "--no-open"]),
    (["--help"], ["--help"]),
])
def test_launcher_forwards_browser_options(tmp_path, arguments, forwarded):
    launcher = tmp_path / "start.sh"
    shutil.copy2(Path(__file__).parents[1] / "start.sh", launcher)
    executable = tmp_path / ".venv" / "bin" / "scraper-agent"
    executable.parent.mkdir(parents=True)
    executable.write_text(f"#!{sys.executable}\nimport json, os, sys\nprint(json.dumps([sys.argv[1:], os.getcwd()]))\n")
    executable.chmod(0o755)
    result = subprocess.run(["bash", str(launcher), *arguments], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [forwarded, str(tmp_path.resolve())]
