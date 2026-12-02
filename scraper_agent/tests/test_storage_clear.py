"""Destructive cleanup is confirmed, owner-scoped and ordered after job shutdown."""
import asyncio

import httpx
import pytest

from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.models import AuthChallenge
from scraper_agent.config.settings import Settings
from scraper_agent.crawler.cache import CrawlCache
from scraper_agent.http_security import COOKIE_NAME, WorkbenchSecurity


@pytest.mark.asyncio
async def test_clear_waits_for_own_jobs_blocks_recreation_and_preserves_other_users(tmp_path, monkeypatch):
    from scraper_agent import api
    settings = Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out')
    monkeypatch.setattr(api, 'settings', settings)
    monkeypatch.setattr(api, 'security', WorkbenchSecurity())
    monkeypatch.setattr(api, 'JOBS', {})
    monkeypatch.setattr(api, 'ARTIFACT_OWNERS', {})
    monkeypatch.setattr(api, 'TASKS', set())
    monkeypatch.setattr(api, 'CLEARING_OWNERS', set())
    closing, allow_close = asyncio.Event(), asyncio.Event()
    target_dir = None
    class PausedAgent:
        def __init__(self, **kwargs):
            self.settings, self.auth = kwargs['settings'], kwargs['auth_callback']
        async def run(self, *args, **kwargs):
            vault = SessionVault(self.settings)
            vault.save_storage_state('account', {'cookies': [], 'origins': []})
            vault.remember_origins('account', 'https://example.com', ['https://api.example.com'])
            cache = CrawlCache(self.settings)
            cache.set_page('https://example.com', 'Private page', 'Private page', 200)
            cache.set_selector_spec('https://example.com', 'goal', {'base_selector': 'main'})
            try:
                await self.auth(AuthChallenge(url='https://example.com/signin', domain='account',
                    reason='Sign in', challenge_type='login_form'))
            finally:
                if self.settings.data_dir == target_dir:
                    closing.set()
                    await allow_close.wait()
                # Simulate a final browser-state write during teardown. Clear must happen afterwards.
                vault.save_storage_state('late', {'cookies': [], 'origins': []})
                cache.set_page('https://example.com/late', 'Late state', 'Late state', 200)
    monkeypatch.setattr(api, 'WebScrapingAgent', PausedAgent)
    transport = httpx.ASGITransport(app=api.app)
    payload = {'urls': ['https://example.com'], 'extraction': {'mode': 'markdown_only'}}
    async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as owner, httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1') as other:
        try:
            assert (await owner.post('/api/storage/clear', json={'confirm': True})).status_code == 401
            await owner.get('/')
            await other.get('/')
            owner_id = api.security.sessions[owner.cookies.get(COOKIE_NAME).strip('"')][0]
            other_id = api.security.sessions[other.cookies.get(COOKIE_NAME).strip('"')][0]
            target_settings = api._settings_for_owner(owner_id)
            other_settings = api._settings_for_owner(other_id)
            target_dir = target_settings.data_dir
            first = (await owner.post('/api/jobs', json=payload)).json()['job_id']
            second = (await other.post('/api/jobs', json=payload)).json()['job_id']
            for _ in range(50):
                await asyncio.sleep(0)
                if api.JOBS[first].pending_challenge and api.JOBS[second].pending_challenge: break
            assert api.JOBS[first].pending_challenge
            assert (await owner.post('/api/storage/clear', json={})).status_code == 400
            assert (await owner.post('/api/storage/clear', json={'confirm': True}, headers={'Origin': 'http://evil.invalid'})).status_code == 403
            assert (await owner.post('/api/storage/clear', json={'confirm': True, 'data_dir': str(other_settings.data_dir)})).status_code == 422
            assert SessionVault(target_settings).has_profile('account')
            report_file = settings.output_dir / 'existing_report.json'
            report_file.write_text('{"preserved":true}')
            legacy = target_dir / 'browser_profiles' / 'account'
            legacy.mkdir(parents=True)
            (legacy / 'state').write_text('old browser state')
            cleanup = asyncio.create_task(owner.post('/api/storage/clear', json={'confirm': True}))
            await asyncio.wait_for(closing.wait(), timeout=3)
            assert not cleanup.done()
            assert (await owner.post('/api/jobs', json=payload)).status_code == 409
            assert (await owner.post('/api/storage/clear', json={'confirm': True})).status_code == 409
            assert api.JOBS[second].pending_challenge is not None
            allow_close.set()
            response = await cleanup
            assert response.status_code == 200
            assert response.json() == {'status': 'cleared', 'cancelled_jobs': 1, 'profiles': 2, 'cache_pages': 2, 'cache_selectors': 1}
            assert api.JOBS[first].status.value == 'failed'
            assert api.JOBS[first]._auth_future is None
            assert not SessionVault(target_settings).list_profiles()
            assert SessionVault(target_settings).load_remembered_origins('account', 'https://example.com') == []
            assert CrawlCache(target_settings).get_page('https://example.com/late') is None
            assert not legacy.exists()
            assert (target_dir / '.vault.key').exists()
            assert report_file.exists()
            assert SessionVault(other_settings).has_profile('account')
            assert CrawlCache(other_settings).get_page('https://example.com')
            assert api.JOBS[second].pending_challenge is not None
        finally:
            allow_close.set()
            tasks = [rt.task for rt in api.JOBS.values() if rt.task and not rt.task.done()]
            for task in tasks: task.cancel()
            if tasks: await asyncio.gather(*tasks, return_exceptions=True)
