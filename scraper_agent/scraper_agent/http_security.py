"""Authentication and per-principal access for HTTP, WebSockets and job artifacts."""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import secrets
import time
from typing import Dict, Optional, Tuple
from urllib.parse import urlsplit

COOKIE_NAME = "scraper_session"
ARTIFACT_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class WorkbenchSecurity:
    def __init__(self) -> None:
        self.sessions: Dict[str, Tuple[str, float]] = {}

    def authenticate(self, connection, settings, bootstrap: bool = False) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """Return (owner, error, new_cookie). Configuration, never the request, grants access."""
        try:
            if connection.url.hostname not in settings.allowed_hosts:
                return None, "Untrusted Host header.", None
            origin = connection.headers.get("origin")
            if origin:
                parsed = urlsplit(origin)
                scheme = "https" if connection.url.scheme in {"https", "wss"} else "http"
                if parsed.scheme != scheme or parsed.netloc != connection.headers.get("host"):
                    return None, "Cross-origin access is not allowed.", None
        except ValueError:
            return None, "Invalid origin or host.", None
        if connection.headers.get("sec-fetch-site") == "cross-site":
            return None, "Cross-site access is not allowed.", None
        configured = {name: token for name, token in settings.api_tokens.items() if token.get_secret_value().strip()}
        if settings.api_token and settings.api_token.get_secret_value().strip():
            configured["shared"] = settings.api_token
        local = connection.client and loopback(connection.client.host)
        if not local and not configured:
            return None, "Remote access requires SCRAPER_API_TOKEN or SCRAPER_API_TOKENS.", None
        authorization = connection.headers.get("authorization", "")
        scheme, _, credential = authorization.partition(" ")
        if scheme.lower() == "basic":
            try:
                credential = base64.b64decode(credential, validate=True).decode().split(":", 1)[1]
            except (ValueError, IndexError, UnicodeError):
                credential = ""
        elif scheme.lower() != "bearer":
            credential = ""
        owner = None
        for name, secret in configured.items():
            if secrets.compare_digest(credential.encode(), secret.get_secret_value().encode()):
                owner = "token:" + hashlib.sha256((name + ':' + credential).encode()).hexdigest()
                break
        cookie = connection.cookies.get(COOKIE_NAME, "")
        now = time.monotonic()
        self.sessions = {key: value for key, value in self.sessions.items() if value[1] > now}
        if owner is None and cookie in self.sessions:
            owner = self.sessions[cookie][0]
        if owner is None and bootstrap and local and not configured:
            owner = "local:" + secrets.token_hex(24)
        if owner is None:
            return None, "Authentication required.", None
        new_cookie = None
        if bootstrap and (cookie not in self.sessions or self.sessions[cookie][0] != owner):
            if len(self.sessions) >= 1024:
                self.sessions.pop(next(iter(self.sessions)))
            new_cookie = secrets.token_urlsafe(32)
            self.sessions[new_cookie] = (owner, now + 12 * 3600)
        return owner, None, new_cookie
