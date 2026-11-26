from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.settings import Settings


def test_secret_redactor():
    redactor = SecretRedactor(["MySecretPass!123"])
    text = "Login failed with password=MySecretPass!123 and encoded=MySecretPass%21123"
    cleaned = redactor.redact(text)
    assert "MySecretPass!123" not in cleaned
    assert "MySecretPass%21123" not in cleaned
    assert "<REDACTED>" in cleaned


def test_session_vault_encryption(tmp_path):
    settings = Settings(data_dir=tmp_path / "agent_data", output_dir=tmp_path / "out")
    vault = SessionVault(settings=settings)

    sample_state = {"cookies": [{"name": "sid", "value": "secret_cookie_val", "domain": "example.com"}], "origins": []}
    enc_path = vault.save_storage_state("https://example.com/login", sample_state)

    assert enc_path.exists()
    raw_bytes = enc_path.read_bytes()
    assert b"secret_cookie_val" not in raw_bytes

    loaded = vault.load_storage_state("example.com")
    assert loaded == sample_state
    assert vault.has_profile("example.com")

    sso_state = {
        "cookies": [{"name": "SID", "value": "google_sid", "domain": ".google.com", "path": "/"}],
        "origins": [{"origin": "https://console.firebase.google.com", "localStorage": [{"name": "token", "value": "abc"}]}],
    }
    vault.save_storage_state("accounts.google.com", sso_state)
    merged = vault.load_merged_storage_state(["example.com", "accounts.google.com"])
    assert merged is not None
    assert len(merged["cookies"]) == 2
    assert len(merged["origins"]) == 1

    assert vault.delete_profile("example.com")
    assert not vault.has_profile("example.com")

    vault.save_storage_state("user_a", sample_state)
    assert vault.clear_all_profiles() >= 1
    assert vault.list_profiles() == []


def test_crawl_cache_isolation_and_clear(tmp_path):
    from scraper_agent.crawler.cache import CrawlCache

    settings = Settings(data_dir=tmp_path / "cache_data", output_dir=tmp_path / "out")
    cache = CrawlCache(settings=settings)
    cache.set_page("https://example.com/me", "<h1>A</h1>", "# A", 200, profile_name="user_a")
    cache.set_page("https://example.com/me", "<h1>B</h1>", "# B", 200, profile_name="user_b")

    assert cache.get_page("https://example.com/me", profile_name="user_a")["markdown"] == "# A"
    assert cache.get_page("https://example.com/me", profile_name="user_b")["markdown"] == "# B"

    res = cache.clear(pages=True, selectors=True)
    assert res["pages"] == 2
    assert cache.get_page("https://example.com/me", profile_name="user_a") is None
