from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scraper_agent.auth.detector import AuthDetector
from scraper_agent.auth.hitl import AuthHandler
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.models import AuthConfig
from scraper_agent.config.settings import Settings


TARGET = 'https://console.firebase.google.com/project/test/crashlytics/app/ios:test'
DENIED = 'The project does not exist or you do not have permission to list apps in the project'


def page_for(text, url=TARGET, html=None):
    page = SimpleNamespace(url=url, content=AsyncMock(return_value=html or f'<body>{text}</body>'),
                           wait_for_timeout=AsyncMock(), goto=AsyncMock())
    page.locator = lambda selector: SimpleNamespace(count=AsyncMock(return_value=0), inner_text=AsyncMock(return_value=text))
    return page


@pytest.mark.asyncio
@pytest.mark.parametrize('status', [200, 403])
async def test_firebase_permission_wall_is_a_challenge_even_with_http_200(status):
    detection = await AuthDetector.inspect(page_for(DENIED), status_code=status)
    assert detection.required
    assert detection.challenge_type == 'access_denied'
    assert 'project ID' in detection.reason
    assert 'roles/firebasecrashlytics.viewer' in detection.reason


@pytest.mark.asyncio
async def test_hidden_bundle_messages_and_unrelated_articles_are_not_permission_walls():
    hidden = f'<script>const message={DENIED!r}</script><p hidden>{DENIED}</p><div style="display:none"><span style="visibility:hidden">{DENIED}</span></div><h1>Crash count: 2</h1>'
    assert not (await AuthDetector.inspect(page_for('Crash count: 2', html=hidden))).required
    assert not (await AuthDetector.inspect(page_for(DENIED, url='https://example.com/article'))).required
    assert not AuthDetector.is_access_denied_html(hidden, TARGET)
    assert AuthDetector.is_access_denied_html(f'<h1>{DENIED}</h1>', TARGET)


@pytest.mark.asyncio
async def test_permission_wall_cannot_be_finalized_or_overwrite_an_existing_profile(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out')
    vault = SessionVault(settings)
    previous = {'cookies': [], 'origins': [], 'marker': 'previous-account'}
    vault.save_storage_state('selected', previous)
    context = SimpleNamespace(storage_state=AsyncMock())
    result = await AuthHandler(vault, SecretRedactor())._finalize_and_save(
        page_for(DENIED), context, 'selected', TARGET, AuthConfig(profile_name='selected'), True,
    )
    assert result is False
    context.storage_state.assert_not_awaited()
    assert vault.load_storage_state('selected') == previous
