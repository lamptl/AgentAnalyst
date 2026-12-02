import asyncio
import json
import subprocess
from unittest.mock import Mock

import httpx
import pytest
from typer.testing import CliRunner

from analyst_agent import api, cli
from analyst_agent.config.settings import AnalystSettings


@pytest.mark.asyncio
async def test_persisted_analysis_reports_appear_in_job_history(tmp_path, monkeypatch):
    out_dir = tmp_path / "outputs"
    saved_dir = out_dir / "analysis_saved123"
    saved_dir.mkdir(parents=True)
    report_payload = {
        "analysis_id": "analysis_saved123",
        "status": "completed",
        "goal": "Benchmark pricing",
        "selected_skills": ["executive_report", "chart_power"],
        "data_sources": ["data.json"],
        "executive_summary": "Saved summary",
    }
    (saved_dir / "analysis.json").write_text(json.dumps(report_payload), encoding="utf-8")

    settings = AnalystSettings(_env_file=None, data_dir=tmp_path / "data", output_dir=out_dir)
    monkeypatch.setattr(api, "settings", settings)
    monkeypatch.setattr(api, "JOBS", {})

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://127.0.0.1") as client:
        await client.get("/")
        res = await client.get("/api/jobs")
        assert res.status_code == 200
        jobs = res.json()["jobs"]
        assert len(jobs) == 1
        assert jobs[0]["job_id"] == "analysis_saved123"
        assert jobs[0]["persisted"] is True

        detail = await client.get("/api/jobs/analysis_saved123")
        assert detail.status_code == 200
        body = detail.json()
        assert body["persisted"] is True
        assert body["report"]["executive_summary"] == "Saved summary"


def test_analyst_serve_opens_browser_after_startup(tmp_path, monkeypatch):
    cli.get_analyst_settings.cache_clear()
    monkeypatch.setenv("ANALYST_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ANALYST_OUTPUT_DIR", str(tmp_path / "outputs"))
    events = []

    async def startup(server, sockets=None):
        events.append("starting")
        await asyncio.sleep(0)
        server.started = True
        events.append("ready")

    monkeypatch.setattr(cli.uvicorn.Server, "startup", startup)
    monkeypatch.setattr(cli.uvicorn.Server, "run", lambda server: asyncio.run(server.startup()))
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: events.append(url))
    try:
        result = CliRunner().invoke(cli.app, ["serve", "--open", "--host", "127.0.0.1", "--port", "8019"])
        assert result.exit_code == 0, result.output
        assert events == ["starting", "ready", "http://127.0.0.1:8019"]
    finally:
        cli.get_analyst_settings.cache_clear()


def test_analyst_doctor_command_runs(tmp_path, monkeypatch):
    cli.get_analyst_settings.cache_clear()
    monkeypatch.setenv("ANALYST_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ANALYST_OUTPUT_DIR", str(tmp_path / "outputs"))
    try:
        result = CliRunner().invoke(cli.app, ["doctor"])
        assert result.exit_code == 0, result.output
        assert "Analyst Agent Environment Doctor" in result.output
        assert "Python >= 3.9" in result.output
    finally:
        cli.get_analyst_settings.cache_clear()


def test_analyst_launcher_resolves_local_venv_and_sets_cwd(tmp_path):
    import shutil
    import sys
    from pathlib import Path

    launcher = tmp_path / "start.sh"
    shutil.copy2(Path(__file__).parents[1] / "start.sh", launcher)
    executable = tmp_path / ".venv" / "bin" / "analyst-agent"
    executable.parent.mkdir(parents=True)
    executable.write_text(f"#!{sys.executable}\nimport json, os, sys\nprint(json.dumps([sys.argv[1:], os.getcwd()]))\n")
    executable.chmod(0o755)
    result = subprocess.run(["bash", str(launcher), "--help"], capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == [["--help"], str(tmp_path.resolve())]


@pytest.mark.asyncio
@pytest.mark.parametrize('legacy,manifest_only', [(True, False), (False, True)])
async def test_history_reopens_legacy_ids_and_reports_without_json_export(tmp_path, monkeypatch, legacy, manifest_only):
    job_id = 'analysis_old123'
    directory = tmp_path / 'outputs' / (f'analysis_{job_id}' if legacy else job_id)
    directory.mkdir(parents=True)
    report = {'analysis_id': directory.name, 'status': 'completed', 'goal': 'Saved analysis', 'selected_skills': []}
    payload = {'analysis_report': report} if manifest_only else report
    (directory / ('task_manifest.json' if manifest_only else 'analysis.json')).write_text(json.dumps(payload))
    settings = AnalystSettings(_env_file=None, data_dir=tmp_path / 'data', output_dir=tmp_path / 'outputs')
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'JOBS', {})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://127.0.0.1') as client:
        await client.get('/')
        history = (await client.get('/api/jobs')).json()['jobs']
        assert [job['job_id'] for job in history] == [job_id]
        result = await client.get('/api/jobs/' + job_id)
        assert result.status_code == 200
        assert result.json()['report'] == report


@pytest.mark.asyncio
async def test_reference_browser_requires_explicit_reference_roots(tmp_path, monkeypatch):
    settings = AnalystSettings(_env_file=None, data_dir=tmp_path / 'data', output_dir=tmp_path / 'outputs')
    monkeypatch.setattr(api, 'settings', settings)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://127.0.0.1') as client:
        await client.get('/')
        result = await client.get('/api/fs/browse?purpose=reference')
        assert result.status_code == 403
        assert 'Allow and select project' in result.json()['detail']
