from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import litellm
from types import SimpleNamespace
from agent_ai import codex, runtime
from agent_ai.config import uses_account_model, read_preference, select_model

from scraper_agent.config.settings import Settings, get_settings
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.extractor.markdown import clean_html
from scraper_agent.extractor.validation import check_output_schema, normalize_inferred_schema, validate_records

# Disable LiteLLM default feedback/help banner
litellm.suppress_debug_info = True


@dataclass
class LLMExtractionResult:
    items: List[Dict[str, Any]] = field(default_factory=list)
    schema: Optional[Dict[str, Any]] = None
    selector_spec: Optional[Dict[str, Any]] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    warnings: List[str] = field(default_factory=list)


def _extract_json_block(text: str) -> Any:
    text = text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if match:
        text = match.group(1).strip()
    return json.loads(text)


def deduplicate_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove duplicate dict records while preserving original order."""
    seen: set[str] = set()
    unique: List[Dict[str, Any]] = []
    for item in items:
        key = json.dumps(item, sort_keys=True, ensure_ascii=False, default=str)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def summarize_llm_error(exc: Exception, model: str) -> str:
    """Convert raw LiteLLM/provider exceptions into a clear, actionable English message."""
    raw = str(exc)
    lower = raw.lower()
    if any(k in lower for k in ("per day", "free_tier", "resource_exhausted", "exceeded your current quota")):
        return f"Model '{model}' exceeded its daily free-tier quota (HTTP 429 RESOURCE_EXHAUSTED)."
    if "429" in lower or "rate limit" in lower:
        return f"Model '{model}' hit API rate limit (HTTP 429 Rate Limit)."
    if "404" in lower or "not found" in lower or "no longer available" in lower:
        return f"Model '{model}' not found or unsupported for the current API key (HTTP 404 Not Found)."
    if any(k in lower for k in ("503", "unavailable", "high demand", "overloaded")):
        return f"Model '{model}' server is temporarily overloaded (HTTP 503 Unavailable)."
    if any(k in lower for k in ("401", "403", "api_key_invalid", "invalid api key", "permission_denied", "authentication")):
        return f"Invalid API key or unauthorized access for model '{model}' (HTTP 401/403)."
    if isinstance(exc, asyncio.TimeoutError) or "timeout" in lower:
        return f"Timed out waiting for response from model '{model}' (Timeout)."
    first_line = raw.strip().splitlines()[0] if raw.strip() else exc.__class__.__name__
    return f"Error calling model '{model}': {first_line[:200]}"


class LLMModelUnavailableError(RuntimeError):
    """The configured model cannot be used with the current provider credentials."""


class LLMExtractor:
    """Extracts structured JSON records from Markdown/HTML using LiteLLM (Gemini-first)."""

    def __init__(self, model: Optional[str] = None, settings: Optional[Settings] = None, redactor: Optional[SecretRedactor] = None) -> None:
        self.schema_warnings: List[str] = []
        self._redactor = redactor or SecretRedactor()
        self._settings = settings or get_settings()
        self._model = select_model(model, self._settings.resolve_default_model())
        env_map = {
            "GEMINI_API_KEY": self._settings.gemini_api_key,
            "OPENAI_API_KEY": self._settings.openai_api_key,
            "ANTHROPIC_API_KEY": self._settings.anthropic_api_key,
            "OLLAMA_API_BASE": self._settings.ollama_api_base,
        }
        for env_key, env_val in ([] if uses_account_model(self._model) else env_map.items()):
            if env_val and not os.environ.get(env_key):
                os.environ[env_key] = env_val

    async def _acompletion_with_retry(self, timeout_s: float = 30.0, **kwargs: Any) -> Any:
        """Call litellm.acompletion with strict per-call timeout and fast backoff on 429/503."""
        if read_preference().provider == "none":
            raise codex.AIConnectionError("AI calls are disabled in AI Connection.")
        kwargs["messages"] = self._redactor.redact_data(kwargs.get("messages", []))
        if uses_account_model(self._model):
            result = await runtime.complete_json(self._model, kwargs["messages"], timeout_s=max(timeout_s, 180))
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result.data)))],
                usage=SimpleNamespace(prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens),
                _hidden_params={"response_cost": 0.0},
            )
        delays = (1.5, 3.0)
        kwargs.setdefault("timeout", timeout_s)
        kwargs.setdefault("num_retries", 0)
        model = str(kwargs.get("model", ""))
        last_exc: Optional[Exception] = None
        for attempt in range(len(delays) + 1):
            try:
                return await asyncio.wait_for(litellm.acompletion(**kwargs), timeout=timeout_s + 5.0)
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                reason = self._redactor.redact(summarize_llm_error(exc, model))
                if any(token in msg for token in ("404", "not found", "no longer available")):
                    sys.stderr.write(f"  [LLM Error] {reason}\n")
                    sys.stderr.flush()
                    raise LLMModelUnavailableError(reason) from exc
                is_transient = any(
                    tok in msg
                    for tok in ("503", "429", "unavailable", "rate limit", "high demand", "overloaded", "timeout")
                ) or isinstance(exc, asyncio.TimeoutError)
                if not is_transient:
                    sys.stderr.write(f"  [LLM Error] {reason}\n")
                    sys.stderr.flush()
                    raise RuntimeError(reason) from exc

                is_daily_quota = any(
                    tok in msg for tok in ("per day", "free_tier", "resource_exhausted", "exceeded your current quota")
                )
                if not is_daily_quota and attempt < len(delays):
                    wait_s = delays[attempt]
                    sys.stderr.write(
                        f"  [LLM Retry {attempt + 1}/{len(delays)}] {reason} -> Retrying in {wait_s:.1f}s...\n"
                    )
                    sys.stderr.flush()
                    await asyncio.sleep(wait_s)
                    continue

                if model.startswith("gemini/"):
                    for alt in (
                        "gemini/gemini-2.5-flash",
                        "gemini/gemini-2.5-flash-lite",
                        "gemini/gemini-2.5-pro",
                    ):
                        if alt == model:
                            continue
                        sys.stderr.write(
                            f"  [LLM Fallback] {reason} -> Switching to fallback model '{alt}'...\n"
                        )
                        sys.stderr.flush()
                        try:
                            alt_kwargs = dict(kwargs)
                            alt_kwargs["model"] = alt
                            return await asyncio.wait_for(
                                litellm.acompletion(**alt_kwargs), timeout=timeout_s + 5.0
                            )
                        except Exception as alt_exc:
                            reason = self._redactor.redact(summarize_llm_error(alt_exc, alt))
                            continue
                sys.stderr.write(f"  [LLM Error] {reason}\n")
                sys.stderr.flush()
                raise RuntimeError(reason) from exc
        assert last_exc is not None
        raise RuntimeError(summarize_llm_error(last_exc, model)) from last_exc

    @staticmethod
    def chunk_text(text: str, max_chars: int = 24000) -> List[str]:
        if len(text) <= max_chars:
            return [text]
        chunks: List[str] = []
        start = 0
        overlap = min(800, max_chars // 10)
        while start < len(text):
            end = min(start + max_chars, len(text))
            chunks.append(text[start:end])
            if end >= len(text):
                break
            start = end - overlap
        return chunks

    async def infer_schema(self, prompt: str) -> Dict[str, Any]:
        """Generate a clean JSON Schema from the user's natural language extraction prompt."""
        self.schema_warnings = []
        sys_msg = (
            "You design concise JSON Schemas for web data extraction. "
            "Return a JSON Schema, not example data or a list of field descriptions. "
            'Use this structure: {"type":"object","properties":{"items":{"type":"array",'
            '"items":{"type":"object","properties":{"field_name":{"type":["string","null"]}}}}},'
            '"required":["items"]}. '
            "Define fields matching the extraction goal. Allow null for missing fields. "
            "Never invent domain-specific fields or filters absent from the goal."
        )
        resp = await self._acompletion_with_retry(
            timeout_s=15.0,
            model=self._model,
            messages=[
                {"role": "system", "content": sys_msg},
                {
                    "role": "user",
                    "content": f"Extraction goal: {prompt}\nReturn a JSON Schema object.",
                },
            ],
            temperature=0.0,
            response_format={"type": "json_object"},
        )
        content = resp.choices[0].message.content or "{}"
        try:
            parsed = _extract_json_block(content)
        except (ValueError, TypeError):
            raise ValueError("Schema inference response was not valid JSON.") from None
        schema, self.schema_warnings = normalize_inferred_schema(parsed)
        return schema

    async def extract(
        self,
        markdown: str,
        prompt: str,
        url: str,
        schema: Optional[Dict[str, Any]] = None,
        max_chunk_chars: int = 24000,
    ) -> LLMExtractionResult:
        if schema is not None:
            check_output_schema(schema)
        chunks = self.chunk_text(markdown, max_chars=max_chunk_chars)
        total_items: List[Dict[str, Any]] = []
        total_prompt_tokens = 0
        total_completion_tokens = 0
        total_cost = 0.0
        warnings: List[str] = []

        schema_instruction = (
            f"Target JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}"
            if schema
            else "Return a JSON object with key 'items' containing an array of extracted objects."
        )

        for idx, chunk in enumerate(chunks):
            user_msg = (
                f"Source URL: {url} (chunk {idx + 1}/{len(chunks)})\n"
                f"Extraction Task: {prompt}\n"
                f"{schema_instruction}\n\n"
                "Rules:\n"
                "- Extract only facts present in the content.\n"
                "- If a field is missing, use null.\n"
                "- Always return valid JSON: {\"items\": [...]}.\n\n"
                f"Content:\n{chunk}"
            )
            resp = await self._acompletion_with_retry(
                model=self._model,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a precise web data extraction agent. Output valid JSON only.",
                    },
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            usage = getattr(resp, "usage", None)
            if usage:
                total_prompt_tokens += getattr(usage, "prompt_tokens", 0) or 0
                total_completion_tokens += getattr(usage, "completion_tokens", 0) or 0
            try:
                total_cost += float(litellm.completion_cost(completion_response=resp) or 0.0)
            except Exception:
                pass

            raw_content = resp.choices[0].message.content or "{}"
            try:
                parsed = _extract_json_block(raw_content)
                if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                    if not parsed['items']:
                        warnings.append(f'Chunk {idx + 1}: model returned an empty items array.')
                    total_items.extend(
                        [item for item in parsed["items"] if isinstance(item, dict)]
                    )
                elif isinstance(parsed, list):
                    total_items.extend([item for item in parsed if isinstance(item, dict)])
                else:
                    warnings.append(f"Chunk {idx + 1} rejected: expected an items array.")
            except (ValueError, TypeError):
                warnings.append(f"Chunk {idx + 1} rejected: malformed JSON.")
                continue

        accepted, issues = validate_records(deduplicate_items(total_items), schema)
        return LLMExtractionResult(
            items=accepted,
            warnings=warnings + issues,
            schema=schema,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            cost_usd=total_cost,
        )

    async def extract_from_screenshot(
        self,
        screenshot_bytes: bytes,
        prompt: str,
        url: str,
        schema: Optional[Dict[str, Any]] = None,
    ) -> LLMExtractionResult:
        """Vision fallback: extract structured JSON from a page screenshot when text extraction yields nothing."""
        if schema is not None:
            check_output_schema(schema)
        b64 = base64.b64encode(screenshot_bytes).decode("ascii")
        schema_instruction = (
            f"Target JSON Schema:\n{json.dumps(schema, ensure_ascii=False)}"
            if schema
            else "Return a JSON object with key 'items' containing an array of extracted objects."
        )
        user_content: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"Source URL: {url}\n"
                    f"Extraction Task: {prompt}\n"
                    f"{schema_instruction}\n\n"
                    "Extract visible facts from the screenshot. Always return valid JSON: {\"items\": [...]}."
                ),
            },
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64}"},
            },
        ]
        try:
            resp = await self._acompletion_with_retry(
                model=self._model,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a precise visual web data extraction agent. Output valid JSON only.",
                    },
                    {"role": "user", "content": user_content},
                ],
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            usage = getattr(resp, "usage", None)
            p_tok = (getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
            c_tok = (getattr(usage, "completion_tokens", 0) or 0) if usage else 0
            cost = 0.0
            try:
                cost = float(litellm.completion_cost(completion_response=resp) or 0.0)
            except Exception:
                pass
            raw_content = resp.choices[0].message.content or "{}"
            parsed = _extract_json_block(raw_content)
            items: List[Dict[str, Any]] = []
            if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                items = [item for item in parsed["items"] if isinstance(item, dict)]
            elif isinstance(parsed, list):
                items = [item for item in parsed if isinstance(item, dict)]
            accepted, issues = validate_records(deduplicate_items(items), schema)
            return LLMExtractionResult(
                items=accepted,
                warnings=issues,
                schema=schema,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                cost_usd=cost,
            )
        except Exception as exc:
            return LLMExtractionResult(items=[], schema=schema, warnings=[f"Vision extraction failed ({type(exc).__name__})."])

    async def generate_css_selector_spec(
        self,
        html_snippet: str,
        prompt: str,
        sample_items: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Ask LLM to synthesize a reusable CSS selector spec for repeated list items."""
        if not sample_items:
            return None
        cleaned_html = clean_html(html_snippet, strip_layout_noise=True)
        fields = list(sample_items[0].keys())
        user_msg = (
            f"Task: {prompt}\n"
            f"Fields to extract: {fields}\n"
            f"Sample extracted item: {json.dumps(sample_items[0], ensure_ascii=False)}\n\n"
            "Given the HTML snippet below, return a JSON CSS selector spec with format:\n"
            '{"base_selector": "css selector for each item container", '
            '"fields": [{"name": "field_name", "selector": "relative css selector", "attribute": "text|href|src"}]}\n'
            "If the page does not have a clean repeating container, return {\"base_selector\": null}.\n\n"
            f"HTML Snippet:\n{cleaned_html[:15000]}"
        )
        try:
            resp = await self._acompletion_with_retry(
                model=self._model,
                messages=[
                    {"role": "system", "content": "You generate accurate CSS selector specs. Output JSON only."},
                    {"role": "user", "content": user_msg},
                ],
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            parsed = _extract_json_block(resp.choices[0].message.content or "{}")
            if isinstance(parsed, dict) and parsed.get("base_selector") and parsed.get("fields"):
                return parsed
        except Exception:
            return None
        return None
