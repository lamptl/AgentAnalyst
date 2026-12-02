from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field, HttpUrl, model_validator


class PaginationMode(str, Enum):
    AUTO = "auto"
    URL_PATTERN = "url_pattern"
    CLICK_SELECTOR = "click_selector"
    INFINITE_SCROLL = "infinite_scroll"
    NONE = "none"


class AuthMode(str, Enum):
    AUTO = "auto"
    PROFILE = "profile"
    CREDENTIALS = "credentials"
    INTERACTIVE = "interactive"
    NONE = "none"


class ExtractionMode(str, Enum):
    AUTO = "auto"
    LLM = "llm"
    CSS = "css"
    MARKDOWN_ONLY = "markdown_only"


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED_AUTH = "paused_auth"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class AuthConfig(BaseModel):
    mode: AuthMode = AuthMode.AUTO
    profile_name: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    totp_secret: Optional[str] = None
    extra_headers: Dict[str, str] = Field(default_factory=dict)
    save_session: bool = True
    allowed_origins: List[HttpUrl] = Field(default_factory=list)


class PaginationConfig(BaseModel):
    mode: PaginationMode = PaginationMode.AUTO
    start_page: int = Field(default=1, ge=1)
    end_page: Optional[int] = Field(default=None, ge=1)
    page_numbers: Optional[List[int]] = None
    url_pattern: Optional[str] = None
    next_button_selector: Optional[str] = None
    max_scrolls: int = Field(default=10, ge=1)

    @model_validator(mode="after")
    def validate_page_range(self) -> "PaginationConfig":
        if self.mode == PaginationMode.URL_PATTERN and not self.url_pattern:
            raise ValueError("url_pattern is required for url_pattern pagination")
        if self.url_pattern:
            from urllib.parse import urlsplit
            if urlsplit(self.url_pattern).scheme.lower() not in ("http", "https"):
                raise ValueError("Pagination URLs must use HTTP or HTTPS")
        if self.end_page is not None and self.end_page < self.start_page:
            raise ValueError("end_page must be >= start_page")
        if self.page_numbers is not None:
            if not self.page_numbers or any(p < 1 for p in self.page_numbers):
                raise ValueError("page_numbers must contain positive integers (>= 1)")
        return self


class CrawlParams(BaseModel):
    total_timeout_s: int = Field(default=600, ge=5)
    page_timeout_ms: int = Field(default=30000, ge=1000)
    max_pages: int = Field(default=10, ge=1)
    max_items: Optional[int] = Field(default=None, ge=1)
    max_depth: int = Field(default=1, ge=1)
    delay_between_pages_s: float = Field(default=1.0, ge=0.0)
    wait_until: Literal["domcontentloaded", "load", "networkidle"] = "domcontentloaded"
    wait_for_selector: Optional[str] = None
    headless: bool = True
    stealth: bool = True
    use_cache: bool = True
    proxy: Optional[str] = None
    viewport_width: int = Field(default=1440, ge=320)
    viewport_height: int = Field(default=900, ge=240)
    capture_screenshots: bool = True


class ExtractionConfig(BaseModel):
    mode: ExtractionMode = ExtractionMode.AUTO
    prompt: str = Field(default="Extract main content")
    output_schema: Optional[Dict[str, Any]] = None
    css_selectors: Optional[Dict[str, Any]] = None
    llm_model: Optional[str] = None
    use_deterministic_cache: bool = True
    use_vision_fallback: bool = True
    max_chunk_chars: int = Field(default=24000, ge=2000)
    allow_empty: bool = False


class CrawlJobRequest(BaseModel):
    urls: List[HttpUrl] = Field(..., min_length=1)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    pagination: PaginationConfig = Field(default_factory=PaginationConfig)
    params: CrawlParams = Field(default_factory=CrawlParams)
    extraction: ExtractionConfig
    export_formats: List[Literal["json", "csv", "markdown", "html"]] = Field(
        default_factory=lambda: ["json", "markdown", "html"]
    )


class AuthChallenge(BaseModel):
    url: str
    domain: str
    reason: str
    challenge_type: Literal["login_form", "http_auth", "captcha", "otp_2fa", "unknown", "origin_approval", "access_denied"]
    has_saved_profile: bool = False
    screenshot_path: Optional[str] = None
    is_headful: bool = False
    origin_purpose: Optional[Literal["navigation", "api"]] = None
    requested_origins: List[str] = Field(default_factory=list)
    source_origin: Optional[str] = None


class AuthResolution(BaseModel):
    action: Literal["use_profile", "credentials", "request_interactive", "interactive_done", "skip", "abort", "approve_origin", "switch_account"]
    username: Optional[str] = None
    password: Optional[str] = None
    totp_secret: Optional[str] = None
    save_session: bool = True
    remember_origins: bool = False


ExtractionMethodType = Literal["llm", "llm_vision", "deterministic", "cache", "markdown_only", "none"]


class ItemMeta(BaseModel):
    """Mandatory provenance metadata attached to every extracted item under `_meta`."""

    item_index: int = Field(..., ge=1, description="1-based index of the item within the job report.")
    page_index: int = Field(..., ge=1, description="1-based index of the crawled page where this item was found.")
    source_url: str = Field(..., description="Actual page URL from which the item was extracted.")
    seed_url: str = Field(..., description="Initial seed URL that led to this page.")
    domain: str = Field(..., description="Domain (netloc) of the source URL.")
    source_title: Optional[str] = Field(default=None, description="HTML <title> of the source page.")
    extraction_method: ExtractionMethodType = Field(
        default="none",
        description="Method that produced this item (llm, llm_vision, deterministic, markdown_only, cache).",
    )
    extracted_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when the item was extracted.",
    )
    content_hash: str = Field(..., description="16-char SHA-256 fingerprint of the item payload (excluding _meta).")


class PageCrawlRecord(BaseModel):
    page_index: int
    url: str
    final_url: Optional[str] = None
    title: Optional[str] = None
    status_code: Optional[int] = None
    success: bool = True
    extraction_method: ExtractionMethodType = "none"
    items_count: int = 0
    unique_new_items: int = 0
    duration_s: float = 0.0
    tokens_used: int = 0
    cost_usd: float = 0.0
    screenshot_path: Optional[str] = None
    error: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    cache_hit: bool = False


class TelemetryMetrics(BaseModel):
    total_duration_s: float = 0.0
    avg_page_duration_s: float = 0.0
    pages_requested: int = 0
    pages_succeeded: int = 0
    pages_failed: int = 0
    raw_items_extracted: int = 0
    unique_items_extracted: int = 0
    duplicates_dropped: int = 0
    items_limit_dropped: int = 0
    cache_hits: int = 0
    deterministic_hits: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0


class JobEvent(BaseModel):
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    event_type: str
    message: str
    data: Dict[str, Any] = Field(default_factory=dict)


class CrawlReport(BaseModel):
    job_id: str
    status: JobStatus
    effective_mode: Optional[str] = None
    llm_model: Optional[str] = None
    started_at: datetime
    completed_at: datetime
    seed_urls: List[str]
    extraction_prompt: str
    resolved_schema: Optional[Dict[str, Any]] = None
    learned_css_selectors: Optional[Dict[str, Any]] = None
    items: List[Dict[str, Any]] = Field(default_factory=list)
    pages: List[PageCrawlRecord] = Field(default_factory=list)
    telemetry: TelemetryMetrics = Field(default_factory=TelemetryMetrics)
    auth_events: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    output_dir: Optional[str] = None
    exported_files: Dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def ensure_items_have_mandatory_meta(self) -> "CrawlReport":
        """Guarantee every item in CrawlReport.items contains a valid `_meta` provenance block."""
        fallback_seed = self.seed_urls[0] if self.seed_urls else ""
        fallback_domain = urlparse(fallback_seed).netloc if fallback_seed else ""
        default_method: ExtractionMethodType = (
            "markdown_only"
            if self.effective_mode == "markdown_only"
            else ("llm" if self.effective_mode in ("llm", "auto") else "deterministic")
        )
        for idx, item in enumerate(self.items, start=1):
            raw_meta = item.get("_meta")
            payload = {k: v for k, v in item.items() if k != "_meta"}
            content_hash = hashlib.sha256(
                json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
            ).hexdigest()[:16]
            if isinstance(raw_meta, dict):
                src_url = str(raw_meta.get("source_url") or item.get("url") or fallback_seed)
                seed_url = str(raw_meta.get("seed_url") or fallback_seed or src_url)
                meta_obj = ItemMeta(
                    item_index=int(raw_meta.get("item_index") or idx),
                    page_index=int(raw_meta.get("page_index") or item.get("page_index") or 1),
                    source_url=src_url,
                    seed_url=seed_url,
                    domain=str(raw_meta.get("domain") or urlparse(src_url).netloc or fallback_domain),
                    source_title=raw_meta.get("source_title"),
                    extraction_method=raw_meta.get("extraction_method") or default_method,
                    extracted_at=raw_meta.get("extracted_at") or self.completed_at,
                    content_hash=str(raw_meta.get("content_hash") or content_hash),
                )
            else:
                src_url = str(item.get("url") or fallback_seed)
                meta_obj = ItemMeta(
                    item_index=idx,
                    page_index=int(item.get("page_index") or 1),
                    source_url=src_url,
                    seed_url=fallback_seed or src_url,
                    domain=urlparse(src_url).netloc or fallback_domain,
                    source_title=item.get("title") if self.effective_mode == "markdown_only" else None,
                    extraction_method=default_method,
                    extracted_at=self.completed_at,
                    content_hash=content_hash,
                )
            item["_meta"] = meta_obj.model_dump(mode="json")
        return self
