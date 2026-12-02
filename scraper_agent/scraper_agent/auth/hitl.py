from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Optional, Tuple
from urllib.parse import urlparse

import pyotp
from playwright.async_api import BrowserContext, Error, Page

from scraper_agent.auth.detector import AuthDetectionResult, AuthDetector
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.models import AuthChallenge, AuthConfig, AuthMode, AuthResolution
from scraper_agent.browser.policy import origin

AuthCallback = Callable[[AuthChallenge], Awaitable[AuthResolution]]


class AuthHandler:
    """Resolves authentication challenges via saved profiles, credentials, or HITL."""

    def __init__(
        self,
        vault: SessionVault,
        redactor: SecretRedactor,
        auth_callback: Optional[AuthCallback] = None,
        auto_resume: bool = True,
        defer_save: bool = False,
    ) -> None:
        self._vault = vault
        self._redactor = redactor
        self._auth_callback = auth_callback
        self.save_session_override: Optional[bool] = None
        self.auto_resume = auto_resume
        self.defer_save = defer_save
        self.status_callback: Callable[[], Optional[int]] = lambda: None
        self._can_reopen = False

    async def _resolve(self, challenge: AuthChallenge, page: Page,
                       initial_url: Optional[str], auth_config: AuthConfig) -> AuthResolution:
        if (self.auto_resume and self._can_reopen and not challenge.is_headful
                and challenge.challenge_type not in {'access_denied', 'origin_approval'}):
            return AuthResolution(action='request_interactive')
        if (not self.auto_resume or not challenge.is_headful
                or challenge.challenge_type in {'access_denied', 'origin_approval'}):
            return await self._auth_callback(challenge)

        async def watch_login() -> AuthResolution:
            source = origin(initial_url or page.url)
            stable = 0
            while True:
                await asyncio.sleep(0.5)
                if page.is_closed():
                    raise RuntimeError('The sign-in browser was closed before authentication completed.')
                try:
                    if origin(page.url) != source:
                        stable = 0
                        continue
                    check = await AuthDetector.inspect(page, status_code=self.status_callback(), initial_url=initial_url)
                    if check.challenge_type == 'access_denied':
                        return AuthResolution(action='interactive_done', save_session=auth_config.save_session)
                    text = (await page.locator('body').inner_text(timeout=1500)).strip()
                    usable = bool(text) and text.lower() not in {'loading', 'loading...', 'please wait', 'đang tải'}
                    stable = stable + 1 if not check.required and usable else 0
                    if stable >= 3:
                        return AuthResolution(action='interactive_done', save_session=auth_config.save_session)
                except (Error, PermissionError):
                    stable = 0  # SSO can replace the execution context between checks.

        manual = asyncio.create_task(self._auth_callback(challenge))
        automatic = asyncio.create_task(watch_login())
        try:
            done, _ = await asyncio.wait({manual, automatic}, return_when=asyncio.FIRST_COMPLETED)
            # An explicit abort/choice wins if it arrived alongside automatic verification.
            return manual.result() if manual in done else automatic.result()
        finally:
            for task in (manual, automatic):
                if not task.done():
                    task.cancel()
            await asyncio.gather(manual, automatic, return_exceptions=True)

    @staticmethod
    def domain_for(url: str, auth_config: AuthConfig) -> str:
        if auth_config.profile_name:
            return auth_config.profile_name
        return urlparse(url).netloc

    def _save_state_for_domains(
        self,
        state: dict,
        domain: str,
        initial_url: Optional[str],
        auth_config: AuthConfig,
    ) -> None:
        self._vault.save_storage_state(domain, state)

    async def _finalize_and_save(
        self,
        page: Page,
        context: BrowserContext,
        domain: str,
        initial_url: Optional[str],
        auth_config: AuthConfig,
        save_session: bool,
    ) -> bool:
        """Wait for SSO redirects/SPA auth bootstrap, navigate to initial_url if needed, verify, and save."""
        init_domain = urlparse(initial_url).netloc if initial_url else domain

        # Wait up to 6s if browser is currently in the middle of an SSO redirect back to init_domain
        for _ in range(6):
            if urlparse(page.url).netloc == init_domain:
                break
            check = await AuthDetector.inspect(page, initial_url=initial_url)
            if check.required:
                break
            await page.wait_for_timeout(1000)

        if initial_url and urlparse(page.url).netloc != init_domain:
            check_now = await AuthDetector.inspect(page)
            if not check_now.required:
                await page.goto(initial_url, wait_until="domcontentloaded")

        # Give SPA (e.g. Firebase Console) a moment to complete OAuth token exchange
        await page.wait_for_timeout(2000)
        final_check = await AuthDetector.inspect(page, status_code=self.status_callback(), initial_url=initial_url)
        if final_check.required:
            return False

        self.save_session_override = save_session and auth_config.save_session
        if self.save_session_override and not self.defer_save:
            state = await context.storage_state(indexed_db=True)
            self._redactor.add_storage_state(state)
            self._save_state_for_domains(state, domain, initial_url, auth_config)
        return True

    async def handle_challenge(
        self,
        page: Page,
        context: BrowserContext,
        detection: AuthDetectionResult,
        auth_config: AuthConfig,
        screenshot_path: Optional[str] = None,
        is_headful: bool = False,
        reopen_headful_cb: Optional[Callable[[str], Awaitable[Page]]] = None,
        initial_url: Optional[str] = None,
        restore_state_cb: Optional[Callable[[dict, str], Awaitable[Page]]] = None,
        switch_account_cb: Optional[Callable[[str], Awaitable[Page]]] = None,
    ) -> Tuple[bool, Page]:
        """Attempt to resolve an auth challenge. Returns (resolved, current_page)."""
        if auth_config.mode == AuthMode.NONE:
            return False, page
        self._can_reopen = reopen_headful_cb is not None

        domain = self.domain_for(initial_url or page.url, auth_config)

        # 1. If credentials were already provided upfront and it's a login form, try filling first
        if (
            detection.challenge_type == "login_form"
            and auth_config.username
            and auth_config.password
        ):
            self._redactor.add_secret(auth_config.password)
            if auth_config.totp_secret:
                self._redactor.add_secret(auth_config.totp_secret)
            filled = await self._fill_login_form(
                page,
                auth_config.username,
                auth_config.password,
                auth_config.totp_secret,
                initial_url=initial_url,
            )
            if filled:
                ok = await self._finalize_and_save(
                    page, context, domain, initial_url, auth_config, auth_config.save_session
                )
                if ok:
                    return True, page

        # 2. Ask user via callback (CLI / Web UI / Agent)
        if not self._auth_callback:
            return False, page

        has_profile = detection.challenge_type != "access_denied" and self._vault.has_profile(domain)
        challenge = AuthChallenge(
            url=self._redactor.redact(page.url),
            domain=domain,
            reason=self._redactor.redact(detection.reason),
            challenge_type=detection.challenge_type,
            has_saved_profile=has_profile,
            screenshot_path=screenshot_path,
            is_headful=is_headful,
        )
        resolution = await self._resolve(challenge, page, initial_url, auth_config)

        if resolution.action == "use_profile":
            state = self._vault.load_storage_state(domain)
            permission_wall = False
            if state:
                if restore_state_cb is not None:
                    page = await restore_state_cb(state, initial_url or page.url)
                    context = page.context
                else:
                    # Compatibility for callers providing only a Page; native crawls restore a full context.
                    if state.get("cookies"):
                        await context.add_cookies(state["cookies"])
                    await page.goto(initial_url or page.url, wait_until="domcontentloaded")
                    current_origin = f"{urlparse(page.url).scheme}://{urlparse(page.url).netloc}"
                    for origin_entry in state.get("origins", []):
                        if origin_entry.get("origin") == current_origin and origin_entry.get("localStorage"):
                            await page.evaluate(
                                """items => {
                                    for (const item of items) window.localStorage.setItem(item.name, item.value);
                                }""", origin_entry["localStorage"],
                            )
                            await page.reload(wait_until="domcontentloaded")
                await page.wait_for_timeout(2000)
                recheck = await AuthDetector.inspect(page, initial_url=initial_url)
                if not recheck.required:
                    self.save_session_override = resolution.save_session and auth_config.save_session
                    return True, page
                permission_wall = recheck.challenge_type == "access_denied"
                if permission_wall:
                    detection = recheck
            # Saved profile did not resolve the login wall -> purge stale profile & re-prompt with interactive default
            if not permission_wall:
                self._vault.delete_profile(domain)
            challenge = AuthChallenge(
                url=self._redactor.redact(page.url),
                domain=domain,
                reason=detection.reason if permission_wall else f"Saved profile expired or not logged in on this page ({detection.reason})",
                challenge_type=detection.challenge_type,
                has_saved_profile=False,
                screenshot_path=screenshot_path,
                is_headful=is_headful,
            )
            resolution = await self._resolve(challenge, page, initial_url, auth_config)

        if resolution.action == "credentials" and resolution.username and resolution.password:
            self._redactor.add_secret(resolution.password)
            if resolution.totp_secret:
                self._redactor.add_secret(resolution.totp_secret)
            ok = await self._fill_login_form(
                page,
                resolution.username,
                resolution.password,
                resolution.totp_secret,
                initial_url=initial_url,
            )
            if ok:
                verified = await self._finalize_and_save(
                    page, context, domain, initial_url, auth_config, resolution.save_session
                )
                if verified:
                    return True, page
            # If automated credentials failed (e.g. Google 2FA phone prompt or bot check), offer interactive fallback
            recheck = await AuthDetector.inspect(page, initial_url=initial_url)
            if recheck.challenge_type == "access_denied":
                detection = recheck
            challenge = AuthChallenge(
                url=self._redactor.redact(page.url),
                domain=domain,
                reason=detection.reason if detection.challenge_type == "access_denied" else "Automated password login incomplete (2FA / Google Prompt or bot check detected). Choose 'interactive' to sign in via the browser window.",
                challenge_type=detection.challenge_type,
                has_saved_profile=False,
                screenshot_path=screenshot_path,
                is_headful=is_headful,
            )
            resolution = await self._resolve(challenge, page, initial_url, auth_config)

        # If user requested interactive login while running headless, switch to headful and re-prompt
        if resolution.action == "request_interactive":
            if reopen_headful_cb is not None and not is_headful:
                page = await reopen_headful_cb(initial_url or page.url)
                context = page.context
                is_headful = True
            challenge = AuthChallenge(
                url=self._redactor.redact(page.url),
                domain=domain,
                reason=self._redactor.redact(detection.reason),
                challenge_type=detection.challenge_type,
                has_saved_profile=False,
                screenshot_path=screenshot_path,
                is_headful=is_headful,
            )
            resolution = await self._resolve(challenge, page, initial_url, auth_config)

        if resolution.action == "abort":
            return False, page
        if resolution.action == "skip":
            return False, page

        for attempt in range(3):
            if resolution.action == "switch_account":
                if switch_account_cb is None:
                    return False, page
                page = await switch_account_cb(initial_url or page.url)
                context = page.context
                is_headful = True
                resolution = await self._resolve(AuthChallenge(
                    url=self._redactor.redact(page.url), domain=domain,
                    reason="Sign in with a Google account authorized for the project, then resume. The previous saved profile is retained until access is verified.",
                    challenge_type="login_form", is_headful=True,
                ), page, initial_url, auth_config)
            if resolution.action != "interactive_done":
                return False, page
            if detection.challenge_type == "access_denied" and initial_url:
                await page.goto(initial_url, wait_until="domcontentloaded")
            verified = await self._finalize_and_save(
                page, context, domain, initial_url, auth_config, resolution.save_session
            )
            if verified:
                return True, page
            recheck = await AuthDetector.inspect(page, initial_url=initial_url)
            if recheck.challenge_type != "access_denied" or attempt == 2:
                return False, page
            detection = recheck
            resolution = await self._resolve(AuthChallenge(
                url=self._redactor.redact(page.url), domain=domain, reason=recheck.reason,
                challenge_type="access_denied", is_headful=is_headful,
            ), page, initial_url, auth_config)

        return False, page

    async def _fill_login_form(
        self,
        page: Page,
        username: str,
        password: str,
        totp_secret: Optional[str] = None,
        initial_url: Optional[str] = None,
    ) -> bool:
        try:
            from scraper_agent.browser.policy import origin
            approved = {origin(initial_url or page.url), *getattr(self, "allowed_auth_origins", set())}
            if origin(page.url) not in approved:
                return False
            user_selectors = [
                'input[type="email"]:visible',
                'input[name*="user" i]:visible',
                'input[name*="email" i]:visible',
                'input[name*="login" i]:visible',
                'input[type="text"]:visible',
            ]
            user_filled = False
            filled_user_loc = None
            for sel in user_selectors:
                loc = page.locator(sel).first
                if await loc.count() > 0:
                    await loc.fill(username)
                    user_filled = True
                    filled_user_loc = loc
                    break

            pass_loc = page.locator('input[type="password"]:visible').first
            # Support 2-step login forms (e.g. Google/Microsoft/Okta where Next reveals password input)
            if await pass_loc.count() == 0 and user_filled and filled_user_loc is not None:
                next_btn = page.locator(
                    'button:has-text("Next"):visible, button:has-text("Tiếp"):visible, button[type="submit"]:visible, input[type="submit"]:visible'
                ).first
                if await next_btn.count() > 0:
                    await next_btn.click()
                else:
                    await filled_user_loc.press("Enter")
                try:
                    await page.locator('input[type="password"]:visible').first.wait_for(
                        state="visible", timeout=8000
                    )
                except Exception:
                    pass
                pass_loc = page.locator('input[type="password"]:visible').first

            if await pass_loc.count() == 0:
                return False
            if origin(page.url) not in approved:
                return False
            await pass_loc.fill(password)

            submit_loc = page.locator(
                'button[type="submit"]:visible, input[type="submit"]:visible, '
                'button:has-text("Sign in"):visible, button:has-text("Log in"):visible, '
                'button:has-text("Login"):visible, button:has-text("Next"):visible, '
                'button:has-text("Tiếp"):visible, button:has-text("Đăng nhập"):visible'
            ).first
            if await submit_loc.count() > 0:
                await submit_loc.click()
            else:
                await pass_loc.press("Enter")

            await page.wait_for_load_state("domcontentloaded", timeout=15000)
            await page.wait_for_timeout(1500)

            # Check if an OTP prompt appeared right after submit
            if totp_secret:
                otp_loc = page.locator(
                    'input[autocomplete="one-time-code"]:visible, input[name*="otp" i]:visible, input[name*="code" i]:visible, input[name*="totp" i]:visible'
                ).first
                if await otp_loc.count() > 0:
                    if origin(page.url) not in approved:
                        return False
                    code = pyotp.TOTP(totp_secret.replace(" ", "")).now()
                    await otp_loc.fill(code)
                    await otp_loc.press("Enter")
                    await page.wait_for_load_state("domcontentloaded", timeout=15000)
                    await page.wait_for_timeout(1500)

            # Wait up to 8s for redirect away from login URL if SSO redirect chain is in progress
            init_domain = urlparse(initial_url).netloc if initial_url else ""
            for _ in range(8):
                if init_domain and urlparse(page.url).netloc == init_domain:
                    break
                if not any(k in page.url.lower() for k in AuthDetector.LOGIN_URL_KEYWORDS):
                    break
                await page.wait_for_timeout(1000)

            check = await AuthDetector.inspect(page, initial_url=initial_url)
            return not check.required
        except Exception:
            return False
