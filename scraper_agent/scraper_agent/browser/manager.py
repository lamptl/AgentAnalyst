from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from scraper_agent.browser.policy import AuthenticatedResourceOriginError, NavigationPolicy, origin
from scraper_agent.config.models import CrawlParams

STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en', 'vi'] });
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
window.chrome = window.chrome || { runtime: {} };
"""


class BrowserManager:
    """Job-local ephemeral contexts; durable session data belongs only in SessionVault."""

    def __init__(self, params: CrawlParams, user_data_dir: Optional[Path] = None,
                 policy: Optional[NavigationPolicy] = None) -> None:
        # user_data_dir is accepted for source compatibility, never opened or written.
        self._params = params
        self._policy = policy
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._headless = params.headless
        self._extra_headers: Dict[str, str] = {}
        self._http_credentials: Dict[str, str] = {}
        self._sessions = []
        self.last_status: Optional[int] = None
        self._navigation_error: Optional[PermissionError] = None
        self._resource_errors: Dict[str, AuthenticatedResourceOriginError] = {}

    @property
    def is_headless(self) -> bool:
        return self._headless

    @property
    def context(self) -> BrowserContext:
        if self._context is None:
            raise RuntimeError("Browser context has not been started")
        return self._context

    async def start(self, storage_state: Optional[Dict[str, Any]] = None,
                    extra_headers: Optional[Dict[str, str]] = None,
                    headless_override: Optional[bool] = None,
                    http_credentials: Optional[Dict[str, str]] = None) -> BrowserContext:
        if headless_override is not None:
            self._headless = headless_override
        if extra_headers is not None:
            self._extra_headers = dict(extra_headers)
        if http_credentials is not None:
            self._http_credentials = dict(http_credentials)
        if self._playwright is None:
            self._playwright = await async_playwright().start()
        kwargs: Dict[str, Any] = {"headless": self._headless, "chromium_sandbox": True,
                                  "args": ["--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"]}
        if self._params.proxy:
            kwargs["proxy"] = {"server": self._params.proxy}
        self._browser = await self._playwright.chromium.launch(**kwargs)
        context_kwargs: Dict[str, Any] = {
            "viewport": {"width": self._params.viewport_width, "height": self._params.viewport_height},
            "ignore_https_errors": False, "service_workers": "block", "accept_downloads": False,
        }
        if storage_state:
            context_kwargs["storage_state"] = storage_state
        if self._http_credentials and self._policy is None:
            context_kwargs['http_credentials'] = self._http_credentials
        self._context = await self._browser.new_context(**context_kwargs)
        if self._params.stealth:
            await self._context.add_init_script(STEALTH_INIT_SCRIPT)
        # Unexpected popup pages must not navigate outside the guarded main page.
        self._context.on("page", self._close_popup)
        if self._policy:
            async def websocket_route(route):
                try:
                    url = route.url.replace("wss://", "https://", 1).replace("ws://", "http://", 1)
                    await self._policy.validate(url, top_level=False)
                    route.connect_to_server()
                except PermissionError:
                    self._policy.violations.append("Blocked WebSocket destination.")
                    await route.close()
            await self._context.route_web_socket("**/*", websocket_route)
        return self._context

    async def _close_popup(self, page: Page) -> None:
        if self._page is not None and page is not self._page:
            await page.close()

    async def new_page(self) -> Page:
        if self._page is None:
            self._page = await self.context.new_page()
            active_page = self._page
            def response_received(response):
                if self._page is active_page and response.request.is_navigation_request() and response.frame == active_page.main_frame:
                    self.last_status = response.status
            self._page.on("response", response_received)
            if self._policy:
                await self._guard_requests(self._page)
        self._page.set_default_timeout(self._params.page_timeout_ms)
        return self._page

    async def _guard_requests(self, page: Page) -> None:
        # CDP pauses every request, including each redirect hop. Playwright route()
        # alone only intercepts the initial URL of some redirect chains.
        session = await self.context.new_cdp_session(page)
        self._sessions.append(session)
        frame_tree = await session.send("Page.getFrameTree")
        main_frame = frame_tree["frameTree"]["frame"]["id"]
        async def paused(event):
            request_id = event["requestId"]
            try:
                url = event["request"]["url"]
                main_navigation = event.get("resourceType") == "Document" and event.get("frameId") == main_frame
                await self._policy.validate(url, top_level=main_navigation)
                headers = dict(event["request"].get("headers", {}))
                if self._policy.credentials_allowed(url):
                    if self._policy.extra_headers_allowed(url):
                        headers.update(self._extra_headers)
                    else:
                        # A public redirect/API grant does not grant the job's supplied secrets.
                        provided = {key.lower(): value for key, value in self._extra_headers.items()}
                        for key in list(headers):
                            name = key.lower()
                            if name not in provided:
                                continue
                            if name == 'cookie':
                                forbidden = {pair.strip() for pair in provided[name].split(';')}
                                clean = '; '.join(pair.strip() for pair in headers[key].split(';') if pair.strip() not in forbidden)
                                if clean:
                                    headers[key] = clean
                                else:
                                    headers.pop(key)
                            elif name != 'authorization' or headers[key] == provided[name]:
                                headers.pop(key)
                else:
                    if event.get('resourceType') in {'XHR', 'Fetch'} and any(
                        key.lower() == 'authorization' for key in headers
                    ):
                        # Silently removing an app-generated OAuth header produces a blank SPA.
                        # Keep the request blocked and surface exact-origin consent to the caller.
                        error = AuthenticatedResourceOriginError(origin(url))
                        self._resource_errors[error.origin] = error
                        self._policy.violations.append(str(error))
                        await session.send('Fetch.failRequest', {'requestId': request_id, 'errorReason': 'BlockedByClient'})
                        return
                    for key in list(headers):
                        if key.lower() in {"authorization", "proxy-authorization", "cookie"} or key.lower() in {k.lower() for k in self._extra_headers}:
                            headers.pop(key)
                await session.send("Fetch.continueRequest", {"requestId": request_id,
                    "headers": [{"name": k, "value": str(v)} for k, v in headers.items()]})
            except PermissionError as exc:
                self._policy.violations.append(str(exc))
                if main_navigation:
                    self._navigation_error = exc
                try:
                    await session.send("Fetch.failRequest", {"requestId": request_id, "errorReason": "BlockedByClient"})
                except Exception:
                    pass  # The context may close while an intercepted request is pending.
            except Exception:
                # Context closure can race with an outstanding paused request.
                try:
                    await session.send("Fetch.failRequest", {"requestId": request_id, "errorReason": "Aborted"})
                except Exception:
                    pass
        session.on("Fetch.requestPaused", paused)
        attempted_auth = set()
        async def auth_required(event):
            challenge = event.get('authChallenge', {})
            request_id = event['requestId']
            credentials = self._http_credentials
            try:
                same_source = (challenge.get('source') == 'Server' and credentials
                               and origin(challenge.get('origin', '')) == origin(credentials['origin']))
            except (PermissionError, ValueError, KeyError):
                same_source = False
            response = {'response': 'CancelAuth'}
            if same_source and request_id not in attempted_auth:
                attempted_auth.add(request_id)
                response = {'response': 'ProvideCredentials', 'username': credentials['username'], 'password': credentials['password']}
            try:
                await session.send('Fetch.continueWithAuth', {'requestId': request_id, 'authChallengeResponse': response})
            except Exception:
                pass  # The context can close after a user abort.
        session.on('Fetch.authRequired', auth_required)
        await session.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}],
                                           'handleAuthRequests': bool(self._http_credentials)})

    async def goto(self, page: Page, url: str, **kwargs: Any):
        self._navigation_error = None
        self._resource_errors.clear()
        if self._policy:
            await self._policy.validate(url)
        try:
            return await page.goto(url, **kwargs)
        except Exception:
            self.check_navigation()
            raise

    def check_navigation(self) -> None:
        """Surface denied redirects, including SPA navigation after DOMContentLoaded."""
        if self._navigation_error:
            raise self._navigation_error
        if self._resource_errors:
            raise next(iter(self._resource_errors.values()))

    def pending_api_origins(self):
        """Snapshot the current discovery batch; later requests need separate consent."""
        return sorted(self._resource_errors)

    async def replace_page(self) -> Page:
        """Discard Chromium's pending error page before retrying an approved redirect."""
        old_page, self._page = self._page, None
        if old_page is not None:
            await old_page.close()
        self._sessions.clear()
        self._navigation_error = None
        self._resource_errors.clear()
        self.last_status = None
        return await self.new_page()

    async def screenshot(self, page: Page, path: Optional[str], redactor: Any) -> bytes:
        # Mask form values and DOM elements containing registered credentials.
        await page.evaluate("""secrets => {
          document.querySelectorAll('input,textarea,[contenteditable=true]').forEach(el => el.dataset.scraperMask = '1');
          document.querySelectorAll('body, body *').forEach(el => {
            if (secrets.some(s => s && (el.textContent || '').includes(s))) el.dataset.scraperMask = '1';
          });
        }""", list(redactor.secrets))
        return await page.screenshot(path=path, full_page=False, mask=[page.locator('[data-scraper-mask="1"]')])

    async def reopen_headful(self, current_url: str) -> Page:
        state = await self.context.storage_state(indexed_db=True)
        await self.close_browser_only()
        await self.start(storage_state=state, headless_override=False)
        page = await self.new_page()
        await self.goto(page, current_url, wait_until="domcontentloaded")
        return page

    async def restore_session(self, state: Dict[str, Any], target_url: str) -> Page:
        await self.close_browser_only()
        await self.start(storage_state=state)
        page = await self.new_page()
        await self.goto(page, target_url, wait_until="domcontentloaded")
        return page

    async def close_browser_only(self) -> None:
        try:
            if self._context:
                await self._context.close()
        finally:
            self._context, self._page = None, None
            self._navigation_error = None
            self._resource_errors.clear()
            self._sessions.clear()
            if self._browser:
                await self._browser.close()
                self._browser = None

    async def close(self) -> None:
        try:
            await self.close_browser_only()
        finally:
            if self._playwright:
                await self._playwright.stop()
                self._playwright = None
