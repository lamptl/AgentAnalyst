import asyncio

import httpx
import pytest

from analyst_agent.config.settings import AnalystSettings


@pytest.mark.asyncio
async def test_analyst_clear_stops_pipeline_and_clears_only_its_embedded_vault(tmp_path, monkeypatch):
    from analyst_agent import api
    from scraper_agent.auth.vault import SessionVault
    from scraper_agent.config.settings import Settings
    from scraper_agent.crawler.cache import CrawlCache
    from scraper_agent.config.models import AuthChallenge
    from scraper_agent.config import settings as scraper_settings_module
    settings = AnalystSettings(_env_file=None, data_dir=tmp_path / 'analyst', output_dir=tmp_path / 'analyst_outputs')
    native = Settings(_env_file=None, data_dir=tmp_path / 'scraper', output_dir=tmp_path / 'scraper_outputs')
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'JOBS', {})
    monkeypatch.setattr(api, 'STORAGE_CLEARING', False)
    monkeypatch.setattr(scraper_settings_module, 'get_settings', lambda: native)
    class PausedManager:
        def __init__(self, **kwargs): self.auth = kwargs['scrape_auth_callback']
        async def run_task(self, request, task_id=None):
            try:
                await self.auth(AuthChallenge(url='https://example.com/signin', domain='account',
                    reason='Sign in', challenge_type='login_form'))
            finally:
                SessionVault(native).save_storage_state('late', {'cookies': [], 'origins': []})
    monkeypatch.setattr(api, 'TaskManagerAgent', PausedManager)
    vault = SessionVault(native)
    vault.save_storage_state('account', {'cookies': [], 'origins': []})
    vault.remember_origins('account', 'https://example.com', ['https://api.example.com'])
    CrawlCache(native).set_page('https://example.com', 'Page', 'Page', 200)
    independent = native.model_copy(update={'data_dir': native.data_dir / 'http_users' / 'other'})
    SessionVault(independent).save_storage_state('other', {'cookies': [], 'origins': []})
    report_file = native.output_dir / 'existing_report.json'
    report_file.write_text('{"preserved":true}')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://127.0.0.1') as client:
        try:
            assert (await client.post('/api/storage/clear', json={'confirm': True})).status_code == 401
            await client.get('/')
            assert (await client.post('/api/storage/clear', json={'confirm': False})).status_code == 400
            result = await client.post('/api/jobs', json={'scrape_tasks': [{'urls': ['https://example.com']}], 'mode': 'deterministic_only'})
            job_id = result.json()['job_id']
            for _ in range(50):
                await asyncio.sleep(0)
                if api.JOBS[job_id].pending_auth_challenge: break
            assert api.JOBS[job_id].pending_auth_challenge
            response = await client.post('/api/storage/clear', json={'confirm': True})
            assert response.status_code == 200
            assert response.json()['cancelled_jobs'] == 1
            assert api.JOBS[job_id].status == 'failed'
            assert api.JOBS[job_id].auth_future is None
            assert not vault.list_profiles()
            assert vault.load_remembered_origins('account', 'https://example.com') == []
            assert CrawlCache(native).get_page('https://example.com') is None
            assert SessionVault(independent).has_profile('other')
            assert report_file.exists()
        finally:
            tasks = [rt.task for rt in api.JOBS.values() if rt.task and not rt.task.done()]
            for task in tasks: task.cancel()
            if tasks: await asyncio.gather(*tasks, return_exceptions=True)
