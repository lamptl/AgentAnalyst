from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Literal, Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from agent_ai.config import primary_model, read_preference, uses_account_model


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_prefix="SCRAPER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_model: Optional[str] = Field(
        default=None,
        description="Default LiteLLM model identifier (auto-detected from available API keys if unset).",
    )
    gemini_api_key: Optional[str] = Field(
        default=None,
        validation_alias="GEMINI_API_KEY",
    )
    openai_api_key: Optional[str] = Field(
        default=None,
        validation_alias="OPENAI_API_KEY",
    )
    anthropic_api_key: Optional[str] = Field(
        default=None,
        validation_alias="ANTHROPIC_API_KEY",
    )
    ollama_api_base: Optional[str] = Field(
        default=None,
        validation_alias="OLLAMA_API_BASE",
    )
    vault_key: Optional[str] = Field(
        default=None,
        description="Fernet key for encrypting saved browser sessions/profiles.",
    )
    data_dir: Path = Field(
        default=Path.home() / ".scraper_agent",
        description="Directory for encrypted profiles, cache DB, and vault key.",
    )
    output_dir: Path = Field(
        default=Path("./outputs"),
        description="Default directory for exported data and reports.",
    )
    api_token: Optional[SecretStr] = None
    api_tokens: Dict[str, SecretStr] = Field(default_factory=dict)
    allowed_hosts: List[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1", "::1"])
    allowed_networks: List[str] = Field(default_factory=list)
    allowed_proxies: List[str] = Field(default_factory=list)
    origin_approval: Literal['auto', 'ask'] = 'auto'
    auto_resume_auth: bool = True

    def ensure_dirs(self) -> None:
        self.data_dir = self.data_dir.expanduser()
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        (self.data_dir / "profiles").mkdir(parents=True, exist_ok=True, mode=0o700)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _is_valid_key(val: Optional[str]) -> bool:
        return bool(val and val.strip() and not val.startswith("your_"))

    def has_llm_credentials(self, model: Optional[str] = None) -> bool:
        if read_preference().provider == "none":
            return False
        if read_preference().provider in {"codex", "gemini"}:
            return True
        if uses_account_model(model):
            return True
        if model is None and read_preference().provider != "legacy":
            return primary_model() is not None
        target = (model or self.llm_model or "").lower()
        if target.startswith(("ollama/", "ollama_chat/")):
            return True

        if target.startswith("openai/"):
            return self._is_valid_key(self.openai_api_key or os.environ.get("OPENAI_API_KEY"))
        if target.startswith("anthropic/"):
            return self._is_valid_key(self.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY"))
        if target.startswith("gemini/"):
            return self._is_valid_key(self.gemini_api_key or os.environ.get("GEMINI_API_KEY"))

        return any(
            self._is_valid_key(v)
            for v in (
                self.gemini_api_key or os.environ.get("GEMINI_API_KEY"),
                self.openai_api_key or os.environ.get("OPENAI_API_KEY"),
                self.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY"),
            )
        ) or self._is_valid_key(self.ollama_api_base or os.environ.get("OLLAMA_API_BASE"))

    def resolve_available_models(self) -> List[str]:
        """Return recommended LiteLLM model IDs matching currently configured API keys."""
        if read_preference().provider != "legacy":
            return [primary_model()] if primary_model() else []
        models: List[str] = []
        if self._is_valid_key(self.gemini_api_key or os.environ.get("GEMINI_API_KEY")):
            models.extend(["gemini/gemini-2.5-flash", "gemini/gemini-2.5-pro", "gemini/gemini-2.5-flash-lite"])
        if self._is_valid_key(self.openai_api_key or os.environ.get("OPENAI_API_KEY")):
            models.extend(["openai/gpt-4o-mini", "openai/gpt-4o"])
        if self._is_valid_key(self.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")):
            models.extend(["anthropic/claude-3-5-sonnet-latest", "anthropic/claude-3-5-haiku-latest"])
        if self._is_valid_key(self.ollama_api_base or os.environ.get("OLLAMA_API_BASE")):
            models.extend(["ollama/llama3.1", "ollama/qwen2.5"])
        if self.llm_model and self.has_llm_credentials(self.llm_model) and self.llm_model not in models:
            models.insert(0, self.llm_model)
        return models

    async def fetch_live_models(self) -> List[str]:
        """Query configured LLM provider APIs to return live available models for the user's API key."""
        import httpx
        if read_preference().provider != "legacy":
            from agent_ai.models import available_account_models
            return await available_account_models()

        live_models: List[str] = []
        baseline = self.resolve_available_models()
        g_key = self.gemini_api_key or os.environ.get("GEMINI_API_KEY")
        if self._is_valid_key(g_key):
            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    resp = await client.get(
                        f"https://generativelanguage.googleapis.com/v1beta/models?key={g_key}"
                    )
                    if resp.status_code == 200:
                        for m in resp.json().get("models", []):
                            methods = m.get("supportedGenerationMethods") or []
                            name = str(m.get("name") or "")
                            if "generateContent" in methods and "gemini" in name:
                                mid = name.replace("models/", "gemini/")
                                if mid not in live_models:
                                    live_models.append(mid)
            except Exception:
                pass

        o_key = self.openai_api_key or os.environ.get("OPENAI_API_KEY")
        if self._is_valid_key(o_key):
            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    resp = await client.get(
                        "https://api.openai.com/v1/models",
                        headers={"Authorization": f"Bearer {o_key}"},
                    )
                    if resp.status_code == 200:
                        for m in resp.json().get("data", []):
                            mid = str(m.get("id") or "")
                            if mid.startswith(("gpt-4", "gpt-3.5", "o1", "o3")):
                                lid = f"openai/{mid}"
                                if lid not in live_models:
                                    live_models.append(lid)
            except Exception:
                pass

        merged: List[str] = []
        for m in baseline + live_models:
            if m and m not in merged:
                merged.append(m)
        return merged

    def resolve_default_model(self) -> Optional[str]:
        """Pick the default LLM model matching configured API keys, or None if no key is set."""
        if read_preference().provider != "legacy":
            return primary_model()
        if self.llm_model and self.has_llm_credentials(self.llm_model):
            return self.llm_model
        available = self.resolve_available_models()
        return available[0] if available else None

    def resolve_default_extraction_mode(self) -> str:
        """Return 'auto' when an LLM key/provider is available, otherwise 'markdown_only'."""
        return "auto" if self.resolve_default_model() is not None else "markdown_only"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
