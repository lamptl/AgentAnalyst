from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from playwright.async_api import Page

from scraper_agent.auth.detector import AuthDetector
from scraper_agent.auth.hitl import AuthCallback, AuthHandler
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.browser.ax_tree import extract_same_domain_links
from scraper_agent.browser.manager import BrowserManager
from scraper_agent.browser.policy import NavigationPolicy, origin
from scraper_agent.config.models import (
    AuthMode,
    CrawlJobRequest,
    CrawlReport,
    ExtractionMode,
    ItemMeta,
    JobEvent,
    JobStatus,
    PageCrawlRecord,
    PaginationMode,
)
from scraper_agent.config.settings import Settings, get_settings
from scraper_agent.crawler.cache import CrawlCache
from scraper_agent.crawler.pagination import PaginationEngine
from scraper_agent.crawler.rate_limiter import DomainRateLimiter
from scraper_agent.extractor.deterministic import DeterministicExtractor
from scraper_agent.extractor.judge import DataQualityJudge
from scraper_agent.extractor.llm_extractor import LLMExtractor
from scraper_agent.extractor.markdown import html_to_clean_markdown
from scraper_agent.extractor.validation import validate_records
from scraper_agent.reporter.builder import ReportBuilder

EventCallback = Callable[[JobEvent], Awaitable[None]]


class CrawlOrchestrator:
    """Coordinates browser navigation, auth/HITL, pagination, hybrid extraction, and reporting."""

    _URL_FIELD_HINTS = ("url", "link", "href", "src", "image", "img", "thumbnail", "avatar")

    @staticmethod
    def _extract_html_title(html: str) -> Optional[str]:
        if not html:
            return None
        try:
            soup = BeautifulSoup(html, "lxml")
            if soup.title and soup.title.string:
                return soup.title.string.strip() or None
        except Exception:
            pass
        return None

    @classmethod
    def _normalize_item_urls(cls, item: Dict[str, Any], base_url: str) -> Dict[str, Any]:
        """Resolve relative URLs (e.g. '/products/1') against the page's base_url."""
        if not base_url:
            return item
        for k, v in list(item.items()):
            if k == "_meta" or not isinstance(v, str):
                continue
            val = v.strip()
            key_lower = k.lower()
            is_url_field = any(h in key_lower for h in cls._URL_FIELD_HINTS)
            if is_url_field and (val.startswith("/") or val.startswith("./") or val.startswith("../")) :
                item[k] = urljoin(base_url, val)
        return item

    @staticmethod
    def _compute_item_hash(item: Dict[str, Any], is_markdown_only: bool = False) -> str:
        """Compute a canonical 16-char SHA-256 fingerprint excluding _meta (and page_index for markdown_only)."""
        excluded = {"_meta", "page_index"} if is_markdown_only else {"_meta"}
        payload = {k: v for k, v in item.items() if k not in excluded}
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def __init__(
        self,
        settings: Optional[Settings] = None,
        auth_callback: Optional[AuthCallback] = None,
        event_callback: Optional[EventCallback] = None,
        llm_extractor: Optional[LLMExtractor] = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._vault = SessionVault(self._settings)
        self._redactor = SecretRedactor()
        self._auth_handler = AuthHandler(self._vault, self._redactor, auth_callback)
        self._event_callback = event_callback
        self._cache = CrawlCache(self._settings)
        self._llm = llm_extractor
        self._reporter = ReportBuilder(self._settings)
        self._run_lock = asyncio.Lock()

    async def _emit(self, event_type: str, message: str, **data: Any) -> None:
        if self._event_callback:
            await self._event_callback(
                JobEvent(event_type=event_type, message=self._redactor.redact(message), data=self._redactor.redact_data(data))
            )

    async def run(self, request: CrawlJobRequest, job_id: Optional[str] = None) -> CrawlReport:
        async with self._run_lock:
            return await self._run(request, job_id)

    async def _run(self, request: CrawlJobRequest, job_id: Optional[str] = None) -> CrawlReport:
        if request.params.proxy and request.params.proxy not in self._settings.allowed_proxies:
            raise ValueError("Proxy must be explicitly approved in SCRAPER_ALLOWED_PROXIES.")
        job_id = job_id or f"job_{uuid.uuid4().hex[:10]}"
        if not re.fullmatch(r"[A-Za-z0-9_-]+", job_id):
            raise ValueError("job_id must contain only letters, digits, underscores or hyphens.")
        # An orchestrator is reusable; credentials and account state are always per run.
        self._redactor = SecretRedactor()
        self._auth_handler = AuthHandler(self._vault, self._redactor, self._auth_handler._auth_callback)
        started_at = datetime.now(timezone.utc)
        job_dir = self._settings.output_dir / job_id
        screenshots_dir = job_dir / "screenshots"
        if request.params.capture_screenshots:
            screenshots_dir.mkdir(parents=True, exist_ok=True)

        if request.auth.password:
            self._redactor.add_secret(request.auth.password)
        if request.auth.totp_secret:
            self._redactor.add_secret(request.auth.totp_secret)

        for name, value in request.auth.extra_headers.items():
            if name.lower() in {"authorization", "proxy-authorization", "cookie", "x-api-key"} or any(hint in name.lower() for hint in ("token", "secret", "api-key")):
                self._redactor.add_secret(value)
        for key in (self._settings.gemini_api_key, self._settings.openai_api_key, self._settings.anthropic_api_key):
            if key:
                self._redactor.add_secret(key)
        llm = self._llm or LLMExtractor(model=request.extraction.llm_model, settings=self._settings, redactor=self._redactor)
        rate_limiter = DomainRateLimiter(base_delay_s=request.params.delay_between_pages_s)

        items: List[Dict[str, Any]] = []
        pages_records: List[PageCrawlRecord] = []
        auth_events: List[str] = []
        warnings: List[str] = []
        errors: List[str] = []
        resolved_schema = request.extraction.output_schema
        last_learned_spec: Optional[Dict[str, Any]] = request.extraction.css_selectors
        raw_items_extracted = 0
        total_prompt_tokens = 0
        total_completion_tokens = 0
        total_cost_usd = 0.0
        status = JobStatus.COMPLETED

        policy = NavigationPolicy([str(url) for url in request.urls],
                                  [str(url) for url in request.auth.allowed_origins], self._settings.allowed_networks)
        self._auth_handler.allowed_auth_origins = {origin(str(url)) for url in request.auth.allowed_origins}
        browser_mgr = BrowserManager(request.params, policy=policy)
        public_cache = request.auth.mode == AuthMode.NONE and not request.auth.extra_headers
        cache_profile = "public"
        cache_enabled = request.params.use_cache and public_cache
        duplicate_count = 0
        limited_count = 0

        effective_mode = request.extraction.mode
        if (
            effective_mode == ExtractionMode.AUTO
            and self._llm is None
            and not request.extraction.css_selectors
            and not self._settings.has_llm_credentials(request.extraction.llm_model)
        ):
            effective_mode = ExtractionMode.MARKDOWN_ONLY
            warnings.append("No LLM API key configured; switched to markdown_only mode (0 API key).")

        active_llm_model = (
            getattr(llm, "_model", None)
            if effective_mode in (ExtractionMode.AUTO, ExtractionMode.LLM)
            else None
        )

        async def _execute() -> None:
            nonlocal resolved_schema, last_learned_spec, raw_items_extracted, total_prompt_tokens, total_completion_tokens, total_cost_usd, status, duplicate_count, limited_count

            await self._emit("started", f"Starting crawl job {job_id} (mode={effective_mode.value})", job_id=job_id)

            # Infer schema only when LLM extraction is active
            if resolved_schema is None and effective_mode in (ExtractionMode.AUTO, ExtractionMode.LLM):
                await self._emit("schema_infer", "Inferring extraction schema from prompt...")
                try:
                    resolved_schema = await llm.infer_schema(request.extraction.prompt)
                except Exception as exc:
                    warnings.append(f"Schema inference fallback: {self._redactor.redact(str(exc))}")

            # A named account snapshot is authoritative; never merge global domain/SSO profiles.
            first_domain = request.auth.profile_name or urlparse(str(request.urls[0])).netloc
            storage_state = None
            if request.auth.mode in (AuthMode.AUTO, AuthMode.PROFILE):
                storage_state = self._vault.load_storage_state(first_domain)
                if storage_state:
                    self._redactor.add_storage_state(storage_state)
                    auth_events.append(f"Loaded saved session profile for '{first_domain}'")
                    await self._emit("auth_profile_loaded", f"Loaded saved profile for {first_domain}")

            await browser_mgr.start(
                storage_state=storage_state,
                extra_headers=request.auth.extra_headers or None,
            )
            page: Page = await browser_mgr.new_page()

            pagination = PaginationEngine(request.pagination, request.params.max_pages)
            page_counter = 0
            seen_item_keys: set[str] = set()

            for seed_url_obj in request.urls:
                seed_url = str(seed_url_obj)
                seed_domain = urlparse(seed_url).netloc
                # Reset learned CSS selector spec per seed URL so different sites/layouts don't collide
                learned_spec: Optional[Dict[str, Any]] = None
                explicit_urls = pagination.build_explicit_urls(seed_url)
                queue: List[Tuple[str, int]] = [(u, 1) for u in explicit_urls] if explicit_urls else [(seed_url, 1)]
                visited: set[str] = set()

                while queue and page_counter < request.params.max_pages:
                    if request.params.max_items and len(items) >= request.params.max_items:
                        break

                    target_url, current_depth = queue.pop(0)
                    if target_url in visited:
                        continue
                    visited.add(target_url)
                    page_counter += 1
                    t0 = time.monotonic()

                    await self._emit("navigating", f"[{page_counter}/{request.params.max_pages}] Navigating to {target_url}", url=target_url, page_index=page_counter)

                    html = ""
                    markdown = ""
                    final_url = target_url
                    page_title: Optional[str] = None
                    status_code: Optional[int] = None
                    extraction_method = "none"
                    page_items: List[Dict[str, Any]] = []
                    page_tokens = 0
                    page_cost = 0.0
                    screenshot_path: Optional[str] = None
                    page_warnings: List[str] = []

                    try:
                        await policy.validate(target_url)
                        cached = (
                            self._cache.get_page(target_url, profile_name=cache_profile)
                            if cache_enabled
                            else None
                        )
                        if cached and AuthDetector.is_login_html(cached.get("html", ""), target_url):
                            # Never use a cached login wall; purge it and fetch live
                            self._cache.delete_page(target_url, profile_name=cache_profile)
                            cached = None

                        if cached:
                            html = cached["html"]
                            markdown = cached["markdown"]
                            status_code = cached.get("status_code")
                            extraction_method = "cache"
                            final_url = cached["final_url"]
                            await policy.validate(final_url)
                        else:
                            await rate_limiter.wait(target_url)
                            is_virtual_anchor = "#" in target_url and target_url.split("#", 1)[0] == page.url.split("#", 1)[0]
                            if not is_virtual_anchor:
                                resp = await browser_mgr.goto(
                                    page, target_url,
                                    wait_until=request.params.wait_until,
                                    timeout=request.params.page_timeout_ms,
                                )
                                status_code = resp.status if resp else None
                                rate_limiter.record_status(target_url, status_code)
                                if status_code and status_code >= 400 and status_code not in (401, 403):
                                    raise RuntimeError(f"HTTP {status_code} response is not a successful crawl.")
                                # Allow SPAs (e.g. Firebase Console) to trigger client-side auth redirects or render data
                                try:
                                    await page.wait_for_load_state("networkidle", timeout=4000)
                                except Exception:
                                    await page.wait_for_timeout(1500)

                            if request.params.wait_for_selector:
                                await page.wait_for_selector(
                                    request.params.wait_for_selector,
                                    timeout=request.params.page_timeout_ms,
                                )

                            # Check Authentication / CAPTCHA
                            detection = await AuthDetector.inspect(page, status_code=status_code, initial_url=target_url)
                            if detection.required:
                                auth_shot = None
                                if request.params.capture_screenshots:
                                    auth_shot = str(screenshots_dir / f"auth_p{page_counter}.png")
                                    await browser_mgr.screenshot(page, auth_shot, self._redactor)

                                await self._emit(
                                    "auth_required",
                                    f"Auth required ({detection.challenge_type}): {detection.reason}",
                                    url=page.url,
                                    challenge_type=detection.challenge_type,
                                )
                                auth_events.append(f"Auth challenge at {page.url}: {detection.reason}")

                                # If interactive mode requested or CAPTCHA detected while headless, switch to headful
                                if (
                                    (request.auth.mode == AuthMode.INTERACTIVE or detection.challenge_type == "captcha")
                                    and browser_mgr.is_headless
                                ):
                                    page = await browser_mgr.reopen_headful(page.url)

                                resolved, page = await self._auth_handler.handle_challenge(
                                    page=page,
                                    context=browser_mgr.context,
                                    detection=detection,
                                    auth_config=request.auth,
                                    screenshot_path=auth_shot,
                                    is_headful=not browser_mgr.is_headless,
                                    reopen_headful_cb=browser_mgr.reopen_headful,
                                    initial_url=target_url,
                                )
                                if not resolved:
                                    raise PermissionError(f"Authentication failed or aborted: {detection.reason}")
                                auth_events.append(f"Authentication resolved for {page.url}")
                                await self._emit("auth_resolved", f"Authentication resolved for {page.url}")
                                # Wait for SPA content to finish loading after login redirect
                                try:
                                    await page.wait_for_load_state("networkidle", timeout=5000)
                                except Exception:
                                    await page.wait_for_timeout(2000)

                            if request.params.capture_screenshots:
                                screenshot_path = str(screenshots_dir / f"page_{page_counter}.png")
                                await browser_mgr.screenshot(page, screenshot_path, self._redactor)

                            final_url = page.url or target_url
                            await policy.validate(final_url)
                            status_code = getattr(browser_mgr, "last_status", None) or status_code
                            if status_code and status_code >= 400:
                                raise RuntimeError(f"HTTP {status_code} response is not a successful crawl.")
                            self._redactor.add_storage_state(await browser_mgr.context.storage_state())
                            html = self._redactor.redact(await page.content()).replace("<REDACTED>", "[REDACTED]")
                            markdown = html_to_clean_markdown(html)

                        page_title = self._extract_html_title(html)

                        # Extraction routing: MARKDOWN_ONLY -> CSS/Deterministic -> LLM
                        learned_spec = request.extraction.css_selectors or learned_spec
                        if effective_mode == ExtractionMode.MARKDOWN_ONLY:
                            page_items = [
                                {
                                    "page_index": page_counter,
                                    "url": final_url,
                                    "title": page_title or "",
                                    "markdown": markdown,
                                }
                            ]
                            extraction_method = "markdown_only"
                        elif effective_mode != ExtractionMode.LLM and (learned_spec or request.extraction.use_deterministic_cache):
                            if learned_spec is None and public_cache:
                                learned_spec = self._cache.get_selector_spec(target_url, request.extraction.prompt)
                            if learned_spec:
                                last_learned_spec = learned_spec
                                det_items = DeterministicExtractor.extract(html, learned_spec)
                                det_items, schema_issues = validate_records(det_items, resolved_schema)
                                page_warnings.extend(schema_issues)
                                if det_items:
                                    page_items = det_items
                                    extraction_method = "deterministic"

                        if (
                            effective_mode in (ExtractionMode.AUTO, ExtractionMode.LLM)
                            and not page_items
                        ):
                            await self._emit("extracting", f"Extracting data with LLM from {target_url}")
                            llm_res = await llm.extract(
                                markdown=self._redactor.redact(markdown),
                                prompt=self._redactor.redact(request.extraction.prompt),
                                url=self._redactor.redact(final_url),
                                schema=resolved_schema,
                                max_chunk_chars=request.extraction.max_chunk_chars,
                            )
                            page_items = llm_res.items
                            page_warnings.extend(getattr(llm_res, "warnings", []))
                            extraction_method = "llm"
                            page_tokens = llm_res.prompt_tokens + llm_res.completion_tokens
                            page_cost = llm_res.cost_usd
                            total_prompt_tokens += llm_res.prompt_tokens
                            total_completion_tokens += llm_res.completion_tokens
                            total_cost_usd += llm_res.cost_usd

                            # Vision fallback when text extraction returns no items
                            if not page_items and request.extraction.use_vision_fallback and not cached:
                                try:
                                    shot_bytes = (
                                        Path(screenshot_path).read_bytes()
                                        if screenshot_path and Path(screenshot_path).exists()
                                        else await browser_mgr.screenshot(page, None, self._redactor)
                                    )
                                    vis_res = await llm.extract_from_screenshot(
                                        screenshot_bytes=shot_bytes,
                                        prompt=self._redactor.redact(request.extraction.prompt),
                                        url=self._redactor.redact(final_url),
                                        schema=resolved_schema,
                                    )
                                    page_warnings.extend(getattr(vis_res, "warnings", []))
                                    if vis_res.items:
                                        page_items = vis_res.items
                                        extraction_method = "llm_vision"
                                    vis_tokens = vis_res.prompt_tokens + vis_res.completion_tokens
                                    page_tokens += vis_tokens
                                    page_cost += vis_res.cost_usd
                                    total_prompt_tokens += vis_res.prompt_tokens
                                    total_completion_tokens += vis_res.completion_tokens
                                    total_cost_usd += vis_res.cost_usd
                                except Exception as exc:
                                    page_warnings.append(f"Vision fallback failed ({type(exc).__name__}).")

                            # Learn selector spec on first successful LLM extraction if multi-page
                            if (
                                effective_mode == ExtractionMode.AUTO
                                and request.extraction.use_deterministic_cache
                                and learned_spec is None
                                and len(page_items) >= 2
                                and request.params.max_pages > 1
                            ):
                                spec = await llm.generate_css_selector_spec(
                                    self._redactor.redact(html), self._redactor.redact(request.extraction.prompt), self._redactor.redact_data(page_items)
                                )
                                if spec:
                                    # Verify selector works on current HTML before caching
                                    verify = DeterministicExtractor.extract(html, spec)
                                    if verify:
                                        learned_spec = spec
                                        last_learned_spec = spec
                                        if public_cache:
                                            self._cache.set_selector_spec(target_url, request.extraction.prompt, spec)

                        page_items, schema_issues = validate_records(page_items, resolved_schema)
                        page_warnings.extend(schema_issues)
                        if effective_mode == ExtractionMode.MARKDOWN_ONLY and not markdown.strip():
                            page_items = []
                        if not page_items and not request.extraction.allow_empty:
                            raise ValueError("No usable records extracted; check selectors, schema or source content.")
                        if page_warnings:
                            status = JobStatus.PARTIAL
                        if cache_enabled and not cached and page_items and not AuthDetector.is_login_html(html, final_url):
                            self._cache.set_page(target_url, self._redactor.redact(html), self._redactor.redact(markdown),
                                                 status_code, profile_name=cache_profile, final_url=final_url)
                        elif cached and not page_items:
                            self._cache.delete_page(target_url, profile_name=cache_profile)
                        page_warnings.extend(DataQualityJudge.evaluate_page(html, page_items, target_url))
                        warnings.extend(page_warnings)

                        raw_items_extracted += len(page_items)
                        is_md_mode = effective_mode == ExtractionMode.MARKDOWN_ONLY
                        page_domain = urlparse(final_url).netloc or seed_domain
                        extracted_ts = datetime.now(timezone.utc)

                        # Normalize relative URLs, deduplicate across pages, and attach mandatory _meta provenance
                        unique_new_items: List[Dict[str, Any]] = []
                        for raw_item in page_items:
                            item_copy = self._normalize_item_urls(self._redactor.redact_data(dict(raw_item)), final_url)
                            content_hash = self._compute_item_hash(item_copy, is_markdown_only=is_md_mode)
                            if content_hash not in seen_item_keys:
                                seen_item_keys.add(content_hash)
                                unique_new_items.append((item_copy, content_hash))  # type: ignore[arg-type]
                            else:
                                duplicate_count += 1

                        if request.params.max_items:
                            remaining = max(0, request.params.max_items - len(items))
                            accepted_pairs = unique_new_items[:remaining]
                            limited_count += len(unique_new_items) - len(accepted_pairs)
                        else:
                            accepted_pairs = unique_new_items

                        for accepted_item, c_hash in accepted_pairs:  # type: ignore[misc]
                            next_idx = len(items) + 1
                            meta = ItemMeta(
                                item_index=next_idx,
                                page_index=page_counter,
                                source_url=final_url,
                                seed_url=seed_url,
                                domain=page_domain,
                                source_title=page_title,
                                extraction_method=extraction_method,  # type: ignore[arg-type]
                                extracted_at=extracted_ts,
                                content_hash=c_hash,
                            )
                            accepted_item["_meta"] = meta.model_dump(mode="json")
                            items.append(accepted_item)

                        pages_records.append(
                            PageCrawlRecord(
                                page_index=page_counter,
                                url=target_url,
                                final_url=final_url,
                                title=page_title,
                                status_code=status_code,
                                success=True,
                                extraction_method=extraction_method,  # type: ignore[arg-type]
                                items_count=len(page_items),
                                unique_new_items=len(accepted_pairs),
                                duration_s=time.monotonic() - t0,
                                tokens_used=page_tokens,
                                cost_usd=page_cost,
                                screenshot_path=screenshot_path,
                                warnings=page_warnings,
                                cache_hit=bool(cached),
                            )
                        )
                        await self._emit(
                            "page_scraped",
                            f"Page {page_counter}: extracted {len(page_items)} items via {extraction_method}",
                            page_index=page_counter,
                            items_count=len(page_items),
                            total_items=len(items),
                        )

                        # Discover next page or deeper same-domain links if not using precomputed explicit URLs
                        if not explicit_urls and page_counter < request.params.max_pages:
                            if not request.params.max_items or len(items) < request.params.max_items:
                                if (
                                    cached
                                    and request.pagination.mode != PaginationMode.NONE
                                    and page.url.split("#", 1)[0] != target_url.split("#", 1)[0]
                                ):
                                    await browser_mgr.goto(
                                        page, target_url.split("#", 1)[0],
                                        wait_until=request.params.wait_until,
                                        timeout=request.params.page_timeout_ms,
                                    )
                                next_url = await pagination.advance_to_next(page, page_counter)
                                if next_url and next_url not in visited:
                                    queue.append((next_url, current_depth))
                                if request.params.max_depth > 1 and current_depth < request.params.max_depth:
                                    for link in await extract_same_domain_links(page):
                                        if link not in visited:
                                            queue.append((link, current_depth + 1))

                    except Exception as exc:
                        err_msg = self._redactor.redact(str(exc))
                        errors.append(self._redactor.redact(f"Page {page_counter} ({target_url}): {err_msg}"))
                        warnings.extend(page_warnings)
                        pages_records.append(
                            PageCrawlRecord(
                                page_index=page_counter,
                                url=target_url,
                                status_code=status_code,
                                success=False,
                                duration_s=time.monotonic() - t0,
                                screenshot_path=screenshot_path,
                                error=err_msg,
                                warnings=page_warnings,
                            )
                        )
                        await self._emit("page_error", f"Error on {target_url}: {err_msg}", url=target_url)

        try:
            await asyncio.wait_for(_execute(), timeout=float(request.params.total_timeout_s))
            if errors and not items:
                status = JobStatus.FAILED
            elif errors:
                status = JobStatus.PARTIAL
        except asyncio.TimeoutError:
            status = JobStatus.TIMEOUT
            warnings.append(f"Job reached total_timeout_s={request.params.total_timeout_s}s; returning partial results.")
            await self._emit("timeout", "Total job timeout reached, finalizing partial report.")
        except Exception as exc:
            status = JobStatus.FAILED
            errors.append(self._redactor.redact(str(exc)))
            await self._emit("failed", f"Job failed: {self._redactor.redact(str(exc))}")
        finally:
            await browser_mgr.close()
        if policy.violations:
            warnings.extend(policy.violations)
            if status == JobStatus.COMPLETED:
                status = JobStatus.PARTIAL if items else JobStatus.FAILED

        completed_at = datetime.now(timezone.utc)
        report = self._reporter.build_and_export(
            job_id=job_id,
            request=request,
            status=status,
            started_at=started_at,
            completed_at=completed_at,
            items=items,
            pages=pages_records,
            resolved_schema=resolved_schema,
            learned_css_selectors=last_learned_spec,
            effective_mode=effective_mode.value,
            llm_model=active_llm_model,
            raw_items_extracted=raw_items_extracted,
            auth_events=auth_events,
            warnings=warnings,
            errors=errors,
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            total_cost_usd=total_cost_usd,
            redactor=self._redactor,
            duplicates_dropped=duplicate_count,
            items_limit_dropped=limited_count,
        )
        await self._emit("completed", f"Job {job_id} finished with status={status.value}", report_dir=report.output_dir)
        return report
