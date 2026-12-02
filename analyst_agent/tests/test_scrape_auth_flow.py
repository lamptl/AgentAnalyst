import asyncio

import httpx
import pytest

from analyst_agent import api
from analyst_agent.config.models import PipelineTaskResult
from analyst_agent.config.settings import AnalystSettings


@pytest.mark.asyncio
@pytest.mark.parametrize('action', ['interactive_done', 'approve_origin', 'switch_account'])
async def test_workbench_pauses_and_resumes_scraper_sign_in(tmp_path, monkeypatch, action):
    settings = AnalystSettings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs')
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'JOBS', {})
    resolutions = []
    remembered = []

    class PausingManager:
        def __init__(self, **kwargs):
            self.callback = kwargs['scrape_auth_callback']
        async def run_task(self, request, task_id=None):
            from scraper_agent.config.models import AuthChallenge
            result = await self.callback(AuthChallenge(
                url='https://accounts.google.com/signin', domain='test-profile', reason='Sign in to continue',
                challenge_type='origin_approval' if action == 'approve_origin' else 'access_denied' if action == 'switch_account' else 'login_form', is_headful=True,
            ))
            resolutions.append(result.action)
            remembered.append(result.remember_origins)
            return PipelineTaskResult(task_id=task_id, status='failed', goal=request.goal,
                                      errors=['Test finishes after successful auth handoff'])

    monkeypatch.setattr(api, 'TaskManagerAgent', PausingManager)
    transport = httpx.ASGITransport(app=api.app)
    async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as client:
        await client.get('/')
        response = await client.post('/api/jobs', json={
            'scrape_tasks': [{'urls': ['https://console.firebase.google.com/'],
                              'auth_allowed_origins': ['https://accounts.google.com']}],
            'mode': 'deterministic_only',
        })
        assert response.status_code == 200
        job_id = response.json()['job_id']
        for _ in range(30):
            await asyncio.sleep(0)
            state = (await client.get('/api/jobs/' + job_id)).json()
            if state['status'] == 'paused_auth':
                break
        assert state['status'] == 'paused_auth'
        assert state['pending_auth_challenge']['is_headful'] is True
        async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as unauthenticated:
            denied = await unauthenticated.post('/api/jobs/' + job_id + '/auth/resume', json={'action': 'interactive_done'})
            assert denied.status_code == 401
        resumed = await client.post('/api/jobs/' + job_id + '/auth/resume', json={'action': action, 'remember_origins': action == 'approve_origin'})
        assert resumed.status_code == 200
        for _ in range(30):
            await asyncio.sleep(0)
            if api.JOBS[job_id].status == 'failed':
                break
        assert resolutions == [action]
        assert remembered == [action == 'approve_origin']
        assert api.JOBS[job_id].pending_auth_challenge is None
        assert api.JOBS[job_id].auth_future is None
        duplicate = await client.post('/api/jobs/' + job_id + '/auth/resume', json={'action': 'interactive_done'})
        assert duplicate.status_code == 409


@pytest.mark.asyncio
async def test_failed_scrape_retains_actionable_policy_error(tmp_path):
    from analyst_agent.pipeline import TaskManagerAgent
    from analyst_agent.config.models import AnalysisMode, PipelineTaskRequest
    from scraper_agent.config.models import CrawlReport, JobStatus
    from datetime import datetime, timezone

    reason = 'Navigation to an unapproved origin was blocked: https://accounts.google.com:443. Add auth_allowed_origins.'
    class FailedScraper:
        async def run(self, request, job_id=None):
            now = datetime.now(timezone.utc)
            return CrawlReport(job_id=job_id, status=JobStatus.FAILED, started_at=now, completed_at=now,
                               seed_urls=[str(url) for url in request.urls], extraction_prompt='test', errors=[reason])
    manager = TaskManagerAgent(
        settings=AnalystSettings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'outputs'),
        scraper_agent_instance=FailedScraper(),
    )
    result = await manager.run_task(PipelineTaskRequest(urls=['https://console.firebase.google.com/'], mode=AnalysisMode.DETERMINISTIC_ONLY))
    assert result.status == 'failed'
    assert reason in result.errors[0]
