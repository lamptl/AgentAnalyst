from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional
from urllib.parse import urlparse

from playwright.async_api import Page


@dataclass
class AuthDetectionResult:
    required: bool
    challenge_type: Literal["login_form", "http_auth", "captcha", "otp_2fa", "unknown"] = "unknown"
    reason: str = ""


class AuthDetector:
    """Detects authentication walls, login forms, 2FA prompts, and CAPTCHAs."""

    LOGIN_URL_KEYWORDS = (
        "/login",
        "/signin",
        "/sign-in",
        "/auth",
        "/sso",
        "/session/new",
        "accounts.google.com",
        "login.microsoftonline.com",
    )
    LOGIN_HTML_MARKERS = (
        'type="password"',
        'name="identifier"',
        "sign in - google accounts",
        "đăng nhập - tài khoản google",
        "use your google account",
        "sử dụng tài khoản google của bạn",
    )
    CAPTCHA_MARKERS = (
        "cf-turnstile",
        "challenges.cloudflare.com",
        "g-recaptcha",
        "h-captcha",
        "verify you are human",
        "checking your browser",
        "are you a robot",
    )
    OTP_MARKERS = (
        'autocomplete="one-time-code"',
        "two-factor",
        "2fa",
        "verification code",
        "enter the code",
        "authenticator",
    )

    @classmethod
    def is_login_html(cls, html: str, url: str = "") -> bool:
        """Fast static check whether raw HTML or URL represents an unauthenticated login wall."""
        url_lower = url.lower()
        if any(k in url_lower for k in cls.LOGIN_URL_KEYWORDS):
            return True
        html_lower = html.lower()
        return any(m in html_lower for m in cls.LOGIN_HTML_MARKERS)

    @classmethod
    async def inspect(
        cls,
        page: Page,
        status_code: Optional[int] = None,
        initial_url: Optional[str] = None,
    ) -> AuthDetectionResult:
        if status_code in (401, 403):
            return AuthDetectionResult(
                required=True,
                challenge_type="http_auth",
                reason=f"HTTP {status_code} Unauthorized/Forbidden",
            )

        current_url = page.url.lower()
        html_lower = (await page.content()).lower()

        for marker in cls.CAPTCHA_MARKERS:
            if marker in html_lower:
                return AuthDetectionResult(
                    required=True,
                    challenge_type="captcha",
                    reason=f"Detected CAPTCHA / bot challenge marker: '{marker}'",
                )

        if any(k in current_url for k in cls.LOGIN_URL_KEYWORDS):
            return AuthDetectionResult(
                required=True,
                challenge_type="login_form",
                reason=f"Authentication URL detected: {page.url}",
            )

        has_password_input = await page.locator('input[type="password"]:visible').count() > 0
        if has_password_input:
            return AuthDetectionResult(
                required=True,
                challenge_type="login_form",
                reason="Detected visible password input field on page",
            )

        # Detect 2-step login forms (e.g. Google/Microsoft where step 1 only shows email/identifier input)
        has_identifier_input = (
            await page.locator(
                'input[name="identifier"]:visible, input[type="email"]:visible, input[autocomplete="username"]:visible'
            ).count()
            > 0
        )
        if has_identifier_input and any(
            kw in html_lower
            for kw in ("sign in", "log in", "đăng nhập", "choose an account", "chọn một tài khoản")
        ):
            return AuthDetectionResult(
                required=True,
                challenge_type="login_form",
                reason="Detected 2-step sign-in / email identifier form on page",
            )

        for marker in cls.OTP_MARKERS:
            if marker in html_lower:
                has_text_input = await page.locator('input[type="text"]:visible, input[type="tel"]:visible, input[type="number"]:visible').count() > 0
                if has_text_input:
                    return AuthDetectionResult(
                        required=True,
                        challenge_type="otp_2fa",
                        reason=f"Detected 2FA/OTP prompt ('{marker}')",
                    )

        return AuthDetectionResult(required=False)
