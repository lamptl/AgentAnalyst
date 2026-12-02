import pytest


@pytest.fixture(autouse=True)
def isolated_provider_credentials(monkeypatch, tmp_path):
    monkeypatch.setenv('AGENT_AI_CONFIG_DIR', str(tmp_path / 'ai-connection'))
    for key in ('GEMINI_API_KEY', 'OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'OLLAMA_API_BASE',
                'SCRAPER_LLM_MODEL', 'SCRAPER_API_TOKEN', 'SCRAPER_API_TOKENS', 'SCRAPER_ALLOWED_NETWORKS',
                'SCRAPER_ORIGIN_APPROVAL', 'SCRAPER_AUTO_RESUME_AUTH'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('SCRAPER_DATA_DIR', str(tmp_path / 'default_state'))
