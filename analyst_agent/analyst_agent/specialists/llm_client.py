from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Optional

import litellm

from analyst_agent.config.settings import AnalystSettings, get_analyst_settings

litellm.suppress_debug_info = True


@dataclass
class LLMCallResult:
    data: Dict[str, Any]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


class ObservedLLMClient:
    """Per-run accounting, including calls whose consumers fall back after validation."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.successful_calls = 0
        self.failed_calls = 0
        self.total_tokens = 0
        self.total_cost_usd = 0.0

    @property
    def model(self) -> str:
        return self.client.model

    async def complete_json(self, system_prompt: str, user_prompt: str, **kwargs: Any) -> LLMCallResult:
        try:
            result = await self.client.complete_json(system_prompt, user_prompt, **kwargs)
        except Exception:
            self.failed_calls += 1
            raise
        self.successful_calls += 1
        self.total_tokens += result.prompt_tokens + result.completion_tokens
        self.total_cost_usd += result.cost_usd
        return result


def extract_json_dict(text: str) -> Dict[str, Any]:
    text = (text or "").strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if match:
        text = match.group(1).strip()
    parsed = json.loads(text)
    if isinstance(parsed, dict):
        return parsed
    return {"items": parsed}


class AnalystLLMClient:
    """Shared LiteLLM wrapper with retry, Gemini fallback, and token/cost accounting."""

    def __init__(self, model: Optional[str] = None, settings: Optional[AnalystSettings] = None) -> None:
        self._settings = settings or get_analyst_settings()
        self._model = model or self._settings.resolve_default_model() or "gemini/gemini-2.5-flash"
        env_map = {
            "GEMINI_API_KEY": self._settings.gemini_api_key,
            "OPENAI_API_KEY": self._settings.openai_api_key,
            "ANTHROPIC_API_KEY": self._settings.anthropic_api_key,
            "OLLAMA_API_BASE": self._settings.ollama_api_base,
        }
        for k, v in env_map.items():
            if v and not os.environ.get(k):
                os.environ[k] = v

    @property
    def model(self) -> str:
        return self._model

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        timeout_s: float = 35.0,
    ) -> LLMCallResult:
        kwargs: Dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "timeout": timeout_s,
            "num_retries": 0,
        }
        delays = (1.5, 3.0)
        last_exc: Optional[Exception] = None

        for attempt in range(len(delays) + 1):
            try:
                resp = await asyncio.wait_for(litellm.acompletion(**kwargs), timeout=timeout_s + 5.0)
                return self._parse_response(resp)
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                is_transient = any(
                    t in msg for t in ("429", "503", "rate limit", "overloaded", "unavailable", "timeout")
                ) or isinstance(exc, asyncio.TimeoutError)
                if is_transient and attempt < len(delays):
                    await asyncio.sleep(delays[attempt])
                    continue
                if self._model.startswith("gemini/"):
                    for alt in ("gemini/gemini-2.5-flash", "gemini/gemini-2.5-flash-lite", "gemini/gemini-2.5-pro"):
                        if alt == self._model:
                            continue
                        try:
                            alt_kw = dict(kwargs)
                            alt_kw["model"] = alt
                            resp = await asyncio.wait_for(litellm.acompletion(**alt_kw), timeout=timeout_s + 5.0)
                            return self._parse_response(resp)
                        except Exception:
                            continue
                raise RuntimeError(f"LLM call failed ({self._model}): {exc}") from exc

        raise RuntimeError(f"LLM call failed ({self._model}): {last_exc}")

    @staticmethod
    def _parse_response(resp: Any) -> LLMCallResult:
        usage = getattr(resp, "usage", None)
        p_tok = (getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
        c_tok = (getattr(usage, "completion_tokens", 0) or 0) if usage else 0
        cost = 0.0
        try:
            cost = float(litellm.completion_cost(completion_response=resp) or 0.0)
        except Exception:
            pass
        raw = resp.choices[0].message.content or "{}"
        return LLMCallResult(
            data=extract_json_dict(raw),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            cost_usd=cost,
        )
