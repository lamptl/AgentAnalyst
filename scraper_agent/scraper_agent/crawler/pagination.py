from __future__ import annotations

from typing import List, Optional
from urllib.parse import urljoin

from playwright.async_api import Page

from scraper_agent.browser.ax_tree import get_pagination_candidates
from scraper_agent.config.models import PaginationConfig, PaginationMode


class PaginationEngine:
    """Generates target page URLs or advances browser pages according to PaginationConfig."""

    def __init__(self, config: PaginationConfig, max_pages: int) -> None:
        self._config = config
        self._max_pages = max_pages

    def build_explicit_urls(self, seed_url: str) -> Optional[List[str]]:
        """If URL_PATTERN or explicit page_numbers are configured, pre-compute the URLs."""
        if self._config.mode != PaginationMode.URL_PATTERN and not self._config.url_pattern:
            return None
        if not self._config.url_pattern:
            return None

        if self._config.page_numbers:
            pages = self._config.page_numbers[: self._max_pages]
        else:
            end = self._config.end_page or (self._config.start_page + self._max_pages - 1)
            pages = list(range(self._config.start_page, end + 1))[: self._max_pages]

        return [self._config.url_pattern.format(page=p) for p in pages]

    async def advance_to_next(self, page: Page, current_step: int) -> Optional[str]:
        """Attempt to advance to the next page in-browser. Returns new URL or None if done."""
        mode = self._config.mode
        if mode == PaginationMode.NONE:
            return None

        if mode == PaginationMode.INFINITE_SCROLL:
            if current_step >= self._config.max_scrolls:
                return None
            prev_height = await page.evaluate("document.body.scrollHeight")
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(1500)
            new_height = await page.evaluate("document.body.scrollHeight")
            if new_height <= prev_height:
                return None
            return f"{page.url}#scroll-{current_step + 1}"

        selector = self._config.next_button_selector
        if not selector and mode == PaginationMode.AUTO:
            candidates = await get_pagination_candidates(page)
            if candidates:
                # Prefer rel="next" or href link first
                for cand in candidates:
                    if cand.get("rel") == "next" or "next" in cand.get("text", "").lower():
                        if cand.get("href") and not cand["href"].startswith("#") and not cand["href"].startswith("javascript:"):
                            return urljoin(page.url, cand["href"])
                        selector = cand["selector"]
                        break
                if not selector and candidates[0].get("href") and not candidates[0]["href"].startswith("javascript:"):
                    return urljoin(page.url, candidates[0]["href"])
                if not selector:
                    selector = candidates[0]["selector"]

        if selector:
            try:
                loc = page.locator(selector).first
                if await loc.count() == 0 or not await loc.is_visible():
                    return None
                href = await loc.get_attribute("href")
                if href and not href.startswith("#") and not href.startswith("javascript:"):
                    return urljoin(page.url, href)
                prev_url = page.url
                prev_text_sig = await page.evaluate(
                    "() => (document.body ? document.body.innerText.slice(0, 500) : '')"
                )
                await loc.click()
                try:
                    await page.wait_for_load_state("domcontentloaded", timeout=8000)
                except Exception:
                    pass
                # Wait briefly for SPA client-side route or DOM content change
                try:
                    await page.wait_for_function(
                        "([u, sig]) => window.location.href !== u || (document.body && document.body.innerText.slice(0, 500) !== sig)",
                        arg=[prev_url, prev_text_sig],
                        timeout=4000,
                    )
                except Exception:
                    await page.wait_for_timeout(800)
                if page.url != prev_url:
                    return page.url
                return f"{page.url}#page-{current_step + 1}"
            except Exception:
                return None

        return None
