from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from scraper_agent.config.models import CrawlParams

STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en', 'vi'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
window.chrome = window.chrome || { runtime: {} };
"""


class BrowserManager:
    """Manages Playwright browser lifecycle, stealth context, persistent profile, and HITL headful switching."""

    def __init__(self, params: CrawlParams, user_data_dir: Optional[Path] = None) -> None:
        self._params = params
        self._user_data_dir = user_data_dir
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._headless = params.headless
        self._extra_headers: Optional[Dict[str, str]] = None

    @property
    def is_headless(self) -> bool:
        return self._headless

    @property
    def context(self) -> BrowserContext:
        if self._context is None:
            raise RuntimeError("Browser context has not been started")
        return self._context

    async def start(
        self,
        storage_state: Optional[Dict[str, Any]] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        headless_override: Optional[bool] = None,
    ) -> BrowserContext:
        if headless_override is not None:
            self._headless = headless_override
        if extra_headers is not None:
            self._extra_headers = extra_headers

        if self._playwright is None:
            self._playwright = await async_playwright().start()

        launch_args = [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ]
        context_kwargs: Dict[str, Any] = {
            "viewport": {
                "width": self._params.viewport_width,
                "height": self._params.viewport_height,
            },
            "user_agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/128.0.0.0 Safari/537.36"
            ),
            "ignore_https_errors": True,
        }
        if self._extra_headers:
            context_kwargs["extra_http_headers"] = self._extra_headers

        if self._user_data_dir is not None:
            self._user_data_dir.mkdir(parents=True, exist_ok=True)
            persistent_kwargs: Dict[str, Any] = {
                "headless": self._headless,
                "args": launch_args,
                **context_kwargs,
            }
            if self._params.proxy:
                persistent_kwargs["proxy"] = {"server": self._params.proxy}
            self._context = await self._playwright.chromium.launch_persistent_context(
                str(self._user_data_dir),
                **persistent_kwargs,
            )
            if storage_state and storage_state.get("cookies"):
                try:
                    await self._context.add_cookies(storage_state["cookies"])
                except Exception:
                    pass
        else:
            launch_kwargs: Dict[str, Any] = {
                "headless": self._headless,
                "args": launch_args,
            }
            if self._params.proxy:
                launch_kwargs["proxy"] = {"server": self._params.proxy}
            self._browser = await self._playwright.chromium.launch(**launch_kwargs)
            if storage_state:
                context_kwargs["storage_state"] = storage_state
            self._context = await self._browser.new_context(**context_kwargs)

        if self._params.stealth:
            await self._context.add_init_script(STEALTH_INIT_SCRIPT)
        return self._context

    async def new_page(self) -> Page:
        if self._context and self._context.pages:
            page = self._context.pages[0]
        else:
            page = await self.context.new_page()
        page.set_default_timeout(self._params.page_timeout_ms)
        return page

    async def reopen_headful(self, current_url: str) -> Page:
        """Restart browser in visible headful mode preserving cookies/storage for HITL login."""
        state: Optional[Dict[str, Any]] = None
        if self._context is not None:
            try:
                state = await self._context.storage_state()
            except Exception:
                state = None
        await self.close_browser_only()
        await self.start(storage_state=state, headless_override=False)
        page = await self.new_page()
        await page.goto(current_url, wait_until="domcontentloaded")
        return page

    async def close_browser_only(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None

    async def close(self) -> None:
        await self.close_browser_only()
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None
