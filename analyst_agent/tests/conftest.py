"""Tests are hermetic: provider credentials never come from the developer's shell."""
import pytest


@pytest.fixture(autouse=True)
def isolated_provider_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_AI_CONFIG_DIR", str(tmp_path / "ai-connection"))
    for name in ("GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_API_BASE",
                 "ANALYST_LLM_MODEL", "ANALYST_API_TOKEN", "ANALYST_ALLOWED_SOURCE_ROOTS", "ANALYST_ALLOWED_REFERENCE_ROOTS"):
        monkeypatch.delenv(name, raising=False)
