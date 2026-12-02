"""A local user can approve one project without editing env or widening other access."""
import json
import os
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from analyst_agent import api
from analyst_agent.config.settings import AnalystSettings
from analyst_agent.reference_projects import grant_reference_project, reference_roots


@pytest.fixture
def project_settings(tmp_path, monkeypatch):
    settings = AnalystSettings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs')
    settings.ensure_dirs()
    monkeypatch.setattr(api, 'settings', settings)
    project = tmp_path / "User's project"
    project.mkdir()
    (project / 'README.md').write_text('Example project')
    return settings, project


@pytest.mark.asyncio
async def test_local_grant_is_explicit_persistent_and_scoped(project_settings):
    settings, project = project_settings
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://127.0.0.1') as client:
        assert (await client.post('/api/reference-projects', json={'path': str(project), 'confirm': True})).status_code == 401
        await client.get('/')
        assert (await client.get('/api/fs/browse?purpose=reference')).status_code == 403
        assert (await client.post('/api/reference-projects', json={'path': str(project)})).status_code == 400
        assert reference_roots(settings) == []
        hostile = await client.post('/api/reference-projects', json={'path': str(project), 'confirm': True}, headers={'Origin': 'https://evil.example'})
        assert hostile.status_code == 403
        result = await client.post('/api/reference-projects', json={'path': str(project), 'confirm': True})
        assert result.status_code == 200
        assert result.json()['path'] == str(project)
        assert api._source_path(str(project), reference=True) == str(project)
        assert (await client.get('/api/fs/browse', params={'purpose': 'reference', 'path': str(project)})).status_code == 200
        outside = await client.get('/api/fs/browse', params={'purpose': 'reference', 'path': str(project.parent)})
        assert outside.status_code == 403
        with pytest.raises(HTTPException) as denied:
            api._source_path(str(project / 'README.md'))
        assert denied.value.status_code == 403  # project grants do not authorize dataset imports
        assert (await client.post('/api/reference-projects', json={'path': str(project), 'confirm': True})).status_code == 200
    restarted = AnalystSettings(_env_file=None, data_dir=settings.data_dir, output_dir=settings.output_dir)
    assert reference_roots(restarted) == [project]
    assert settings.allowed_reference_roots == []  # env settings have not been mutated
    store = settings.data_dir / '.reference-projects.json'
    assert len(json.loads(store.read_text())['projects']) == 1
    assert os.stat(store).st_mode & 0o777 == 0o600


@pytest.mark.asyncio
async def test_remote_authenticated_client_cannot_grant_host_projects(project_settings):
    settings, project = project_settings
    settings.api_token = SecretStr('deployment-test-token')
    transport = httpx.ASGITransport(app=api.app, client=('203.0.113.5', 1234))
    async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1', headers={'Authorization': 'Bearer deployment-test-token'}) as client:
        result = await client.post('/api/reference-projects', json={'path': str(project), 'confirm': True})
        assert result.status_code == 403
        assert 'local browser' in result.json()['detail']
    assert reference_roots(settings) == []


@pytest.mark.parametrize('kind', ['root', 'home', 'relative', 'file', 'missing', 'hidden'])
def test_invalid_project_is_not_persisted(project_settings, kind):
    settings, project = project_settings
    hidden = project / '.private'
    hidden.mkdir()
    value = {'root': '/', 'home': str(Path.home()), 'relative': 'relative/project',
             'file': str(project / 'README.md'), 'missing': str(project / 'missing'), 'hidden': str(hidden)}[kind]
    with pytest.raises((ValueError, OSError)):
        grant_reference_project(settings, value)
    assert reference_roots(settings) == []
    assert not (settings.data_dir / '.reference-projects.json').exists()


def test_malformed_grants_fail_closed_and_configured_roots_are_retained(project_settings):
    settings, project = project_settings
    settings.allowed_reference_roots = [project]
    store = settings.data_dir / '.reference-projects.json'
    for payload in ['{invalid', json.dumps({'version': 1, 'projects': ['/']}), json.dumps({'version': 1, 'projects': 'wrong-type'})]:
        store.write_text(payload)
        assert reference_roots(settings) == [project]
