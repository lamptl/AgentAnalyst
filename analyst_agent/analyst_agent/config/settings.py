from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from agent_ai.config import primary_model, read_preference, uses_account_model


class AnalystSettings(BaseSettings):
    """Independent application settings for analyst_agent loaded from its own .env and ANALYST_ env vars."""

    model_config = SettingsConfigDict(
        env_prefix="ANALYST_",
        env_file=(str(Path(__file__).resolve().parents[2] / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_model: Optional[str] = Field(
        default=None,
        description="Default LiteLLM model identifier (auto-detected from API keys if unset).",
    )
    gemini_api_key: Optional[str] = Field(default=None, validation_alias="GEMINI_API_KEY")
    openai_api_key: Optional[str] = Field(default=None, validation_alias="OPENAI_API_KEY")
    anthropic_api_key: Optional[str] = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    ollama_api_base: Optional[str] = Field(default=None, validation_alias="OLLAMA_API_BASE")

    data_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2] / ".analyst_data",
        description="Independent directory for analyst_agent custom skills and state.",
    )
    output_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2] / "outputs",
        description="Directory where analyst_agent exports analysis reports and skill artifacts.",
    )
    scraper_output_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[3] / "scraper_agent" / "outputs",
        description="Directory to discover available scraper_agent job outputs for convenience.",
    )
    default_skills: str = Field(
        default="executive_report,trend_analysis,chart_power,project_improver,slide_deck_builder",
        description="Default comma-separated skills when running single-command analysis (ANALYST_DEFAULT_SKILLS).",
    )
    default_goal: str = Field(
        default="Analyze trends, create charts, assess data quality, build presentation slides, and recommend actionable improvements.",
        description="Default analysis goal when not passed via CLI (ANALYST_DEFAULT_GOAL).",
    )
    default_ref_project: Optional[str] = Field(
        default=None,
        description="Optional default Reference Project path configured in .env (ANALYST_DEFAULT_REF_PROJECT).",
    )
    port: int = Field(
        default=8001,
        description="Default port for analyst-agent Web UI server (ANALYST_PORT).",
    )
    api_token: Optional[SecretStr] = None
    allowed_hosts: List[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1", "::1"])
    allowed_source_roots: List[Path] = Field(default_factory=list)
    allowed_reference_roots: List[Path] = Field(default_factory=list)
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1)
    remediation_codex_bin: str = Field(default="codex", description="Server-owned path to the Codex CLI used for isolated repair drafts.")
    remediation_timeout_s: int = Field(default=900, ge=10, le=3600)

    def source_roots(self) -> List[Path]:
        return [self.data_dir / "uploads", self.scraper_output_dir, self.output_dir, *self.allowed_source_roots]

    def ensure_dirs(self) -> None:
        self.output_dir = self.output_dir.expanduser()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.data_dir = self.data_dir.expanduser()
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            self.data_dir = self.output_dir / ".analyst_data"
            self.data_dir.mkdir(parents=True, exist_ok=True)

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
        if read_preference().provider != "legacy":
            return [primary_model()] if primary_model() else []
        models: List[str] = []
        if self._is_valid_key(self.gemini_api_key or os.environ.get("GEMINI_API_KEY")):
            models.extend(
                [
                    "gemini/gemini-2.5-flash",
                    "gemini/gemini-2.5-pro",
                    "gemini/gemini-2.5-flash-lite",
                    "gemini/gemini-2.0-flash",
                ]
            )
        if self._is_valid_key(self.openai_api_key or os.environ.get("OPENAI_API_KEY")):
            models.extend(["openai/gpt-4o-mini", "openai/gpt-4o", "openai/o3-mini"])
        if self._is_valid_key(self.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY")):
            models.extend(["anthropic/claude-3-5-sonnet-latest", "anthropic/claude-3-5-haiku-latest"])
        if self._is_valid_key(self.ollama_api_base or os.environ.get("OLLAMA_API_BASE")):
            models.extend(["ollama/llama3.1", "ollama/qwen2.5"])
        if self.llm_model and self.has_llm_credentials(self.llm_model) and self.llm_model not in models:
            models.insert(0, self.llm_model)
        return models

    async def fetch_live_models(self) -> List[str]:
        """
        Query configured LLM provider APIs (Gemini, OpenAI, Ollama) with a fast timeout
        to return the actual available models for the user's API key, falling back to recommended models.
        """
        import httpx
        if read_preference().provider != "legacy":
            from agent_ai.models import available_account_models
            return await available_account_models()

        live_models: List[str] = []
        baseline = self.resolve_available_models()

        # 1. Google Gemini live models
        g_key = self.gemini_api_key or os.environ.get("GEMINI_API_KEY")
        if self._is_valid_key(g_key):
            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    resp = await client.get(
                        f"https://generativelanguage.googleapis.com/v1beta/models?key={g_key}"
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        for m in data.get("models", []):
                            methods = m.get("supportedGenerationMethods") or []
                            name = str(m.get("name") or "")
                            if "generateContent" in methods and "gemini" in name:
                                litellm_id = name.replace("models/", "gemini/")
                                if litellm_id not in live_models:
                                    live_models.append(litellm_id)
            except Exception:
                pass

        # 2. OpenAI live models
        o_key = self.openai_api_key or os.environ.get("OPENAI_API_KEY")
        if self._is_valid_key(o_key):
            try:
                async with httpx.AsyncClient(timeout=4.0) as client:
                    resp = await client.get(
                        "https://api.openai.com/v1/models",
                        headers={"Authorization": f"Bearer {o_key}"},
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        for m in data.get("data", []):
                            mid = str(m.get("id") or "")
                            if mid.startswith(("gpt-4", "gpt-3.5", "o1", "o3")):
                                litellm_id = f"openai/{mid}"
                                if litellm_id not in live_models:
                                    live_models.append(litellm_id)
            except Exception:
                pass

        # 3. Local Ollama live models
        ollama_base = self.ollama_api_base or os.environ.get("OLLAMA_API_BASE")
        if self._is_valid_key(ollama_base):
            try:
                async with httpx.AsyncClient(timeout=2.5) as client:
                    resp = await client.get(f"{ollama_base.rstrip('/')}/api/tags")
                    if resp.status_code == 200:
                        data = resp.json()
                        for m in data.get("models", []):
                            mname = str(m.get("name") or "")
                            if mname:
                                litellm_id = f"ollama/{mname}"
                                if litellm_id not in live_models:
                                    live_models.append(litellm_id)
            except Exception:
                pass

        # Merge baseline recommended models at the top so preferred defaults appear first
        merged: List[str] = []
        for m in baseline + live_models:
            if m and m not in merged:
                merged.append(m)
        return merged

    def resolve_default_model(self) -> Optional[str]:
        if read_preference().provider != "legacy":
            return primary_model()
        if self.llm_model and self.has_llm_credentials(self.llm_model):
            return self.llm_model
        available = self.resolve_available_models()
        return available[0] if available else None

    def resolve_default_analysis_mode(self) -> str:
        return "auto" if self.resolve_default_model() is not None else "deterministic_only"


@lru_cache(maxsize=1)
def get_analyst_settings() -> AnalystSettings:
    s = AnalystSettings()
    s.ensure_dirs()
    return s
