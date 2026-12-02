from concurrent.futures import ThreadPoolExecutor

import pytest

from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.settings import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path / 'state', output_dir=tmp_path / 'out')


def test_approvals_are_exact_and_bound_to_profile_source_and_vault(settings, tmp_path):
    vault = SessionVault(settings)
    api = 'https://firebase.clients6.google.com'
    source = 'https://console.firebase.google.com/project/test'
    vault.remember_origins('account_a', source, [api])
    assert SessionVault(settings).load_remembered_origins('account_a', source) == [api + ':443']
    assert vault.load_remembered_origins('account_b', source) == []
    assert vault.load_remembered_origins('account_a', 'https://other.example.com') == []
    other = SessionVault(settings.model_copy(update={'data_dir': tmp_path / 'other_principal'}))
    assert other.load_remembered_origins('account_a', source) == []
    assert 'https://new.clients6.google.com:443' not in vault.load_remembered_origins('account_a', source)
    for path in vault._approvals_path('account_a').glob('*.enc'):
        assert api.encode() not in path.read_bytes()
    with pytest.raises(ValueError, match='exact origins'):
        vault.remember_origins('account_a', source, ['https://*.google.com'])


def test_profile_logout_revokes_remembered_origins(settings):
    vault = SessionVault(settings)
    source = 'https://console.firebase.google.com'
    vault.save_storage_state('account_a', {'cookies': [], 'origins': []})
    vault.remember_origins('account_a', source, ['https://firebase.clients6.google.com'])
    assert vault.delete_profile('account_a')
    assert SessionVault(settings).load_remembered_origins('account_a', source) == []
    vault.remember_origins('account_b', source, ['https://firebase.clients6.google.com'])
    vault.clear_all_profiles()
    assert vault.load_remembered_origins('account_b', source) == []


def test_concurrent_approvals_do_not_overwrite_each_other(settings):
    def remember(index):
        SessionVault(settings).remember_origins('account_a', 'https://console.firebase.google.com', [f'https://api{index}.example.com'])
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(remember, range(10)))
    origins = SessionVault(settings).load_remembered_origins('account_a', 'https://console.firebase.google.com')
    assert len(origins) == 10
