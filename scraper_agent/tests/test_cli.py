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
