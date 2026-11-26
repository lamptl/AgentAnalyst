from __future__ import annotations

from typing import Awaitable, Callable, Optional, Tuple
from urllib.parse import urlparse

import pyotp
from playwright.async_api import BrowserContext, Page

from scraper_agent.auth.detector import AuthDetectionResult, AuthDetector
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.models import AuthChallenge, AuthConfig, AuthMode, AuthResolution

AuthCallback = Callable[[AuthChallenge], Awaitable[AuthResolution]]


class AuthHandler:
    """Resolves authentication challenges via saved profiles, credentials, or HITL."""

    def __init__(
        self,
        vault: SessionVault,
        redactor: SecretRedactor,
        auth_callback: Optional[AuthCallback] = None,
    ) -> None:
        self._vault = vault
        self._redactor = redactor
        self._auth_callback = auth_callback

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
        final_check = await AuthDetector.inspect(page, initial_url=initial_url)
        if final_check.required:
            return False

        if save_session:
            state = await context.storage_state()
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
    ) -> Tuple[bool, Page]:
        """Attempt to resolve an auth challenge. Returns (resolved, current_page)."""
        if auth_config.mode == AuthMode.NONE:
            return False, page

        domain = self.domain_for(initial_url or page.url, auth_config)
        init_domain = urlparse(initial_url).netloc if initial_url else domain

        # 1. If credentials were already provided upfront and it's a login form, try filling first
        if (
            auth_config.mode == AuthMode.CREDENTIALS
            and detection.challenge_type == "login_form"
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

        has_profile = self._vault.has_profile(init_domain) or self._vault.has_profile(domain)
        challenge = AuthChallenge(
            url=self._redactor.redact(page.url),
            domain=domain,
            reason=self._redactor.redact(detection.reason),
            challenge_type=detection.challenge_type,
            has_saved_profile=has_profile,
            screenshot_path=screenshot_path,
            is_headful=is_headful,
        )
        resolution = await self._auth_callback(challenge)

        if resolution.action == "use_profile":
            state = self._vault.load_storage_state(domain)
            if state:
                if state.get("cookies"):
                    await context.add_cookies(state["cookies"])
                target_nav = initial_url or page.url
                await page.goto(target_nav, wait_until="domcontentloaded")
                await page.wait_for_timeout(2000)
                current_origin = f"{urlparse(page.url).scheme}://{urlparse(page.url).netloc}"
                for origin_entry in state.get("origins", []):
                    if origin_entry.get("origin") == current_origin and origin_entry.get("localStorage"):
                        pairs = origin_entry["localStorage"]
                        await page.evaluate(
                            """(items) => {
                                for (const item of items) {
                                    window.localStorage.setItem(item.name, item.value);
                                }
                            }""",
                            pairs,
                        )
                        await page.reload(wait_until="domcontentloaded")
                        await page.wait_for_timeout(1500)
                recheck = await AuthDetector.inspect(page, initial_url=initial_url)
                if not recheck.required:
                    return True, page
            # Saved profile did not resolve the login wall -> purge stale profile & re-prompt with interactive default
            self._vault.delete_profile(domain)
            self._vault.delete_profile(init_domain)
            challenge = AuthChallenge(
                url=self._redactor.redact(page.url),
                domain=domain,
                reason=f"Saved profile expired or not logged in on this page ({detection.reason})",
                challenge_type=detection.challenge_type,
                has_saved_profile=False,
                screenshot_path=screenshot_path,
                is_headful=is_headful,
            )
            resolution = await self._auth_callback(challenge)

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
            challenge = AuthChallenge(
                url=self._redactor.redact(page.url),
                domain=domain,
                reason="Automated password login incomplete (2FA / Google Prompt or bot check detected). Choose 'interactive' to sign in via the browser window.",
                challenge_type=detection.challenge_type,
                has_saved_profile=False,
                screenshot_path=screenshot_path,
                is_headful=is_headful,
            )
            resolution = await self._auth_callback(challenge)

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
            resolution = await self._auth_callback(challenge)

        if resolution.action == "abort":
            return False, page
        if resolution.action == "skip":
            return False, page

        if resolution.action == "interactive_done":
            verified = await self._finalize_and_save(
                page, context, domain, initial_url, auth_config, resolution.save_session
            )
            return verified, page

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
