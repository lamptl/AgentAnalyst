"""Authentication and per-principal access for HTTP, WebSockets and job artifacts."""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from typing import Dict, Optional, Tuple
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from scraper_agent.auth.vault import load_or_create_vault_key

COOKIE_NAME = "scraper_session"
SESSION_TTL = 12 * 3600
IDENTITY_TTL = 30 * 24 * 3600
ARTIFACT_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


def loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class WorkbenchSecurity:
    def __init__(self) -> None:
        self.sessions: Dict[str, Tuple[str, float]] = {}

    @staticmethod
    def _codec(settings) -> Fernet:
        root_key = base64.urlsafe_b64decode(load_or_create_vault_key(settings))
        signing_key = hmac.new(root_key, b"scraper-workbench-session-v1", hashlib.sha256).digest()
        return Fernet(base64.urlsafe_b64encode(signing_key))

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
        active_owners = set()
        for name, secret in configured.items():
            principal = "token:" + hashlib.sha256((name + ':' + secret.get_secret_value()).encode()).hexdigest()
            active_owners.add(principal)
            if secrets.compare_digest(credential.encode(), secret.get_secret_value().encode()):
                owner = principal
        cookie = connection.cookies.get(COOKIE_NAME, "")
        now = time.monotonic()
        self.sessions = {key: value for key, value in self.sessions.items() if value[1] > now}
        renew = False
        if owner is None and cookie in self.sessions:
            candidate = self.sessions[cookie][0]
            if candidate in active_owners or (not configured and local and candidate.startswith("local:")):
                owner = candidate
        if owner is None and cookie.startswith("v1.") and len(cookie) < 4096:
            try:
                payload = json.loads(self._codec(settings).decrypt(cookie[3:].encode(), ttl=IDENTITY_TTL))
                candidate = payload["owner"]
                expires = float(payload["expires"])
                valid_owner = candidate in active_owners or (not configured and local and candidate.startswith("local:"))
                renew = expires <= time.time()
                # Local bootstrap already grants access; retain the browser's proven identity.
                if valid_owner and (not renew or (bootstrap and local and not configured)):
                    owner = candidate
            except (InvalidToken, ValueError, KeyError, TypeError, AttributeError):
                pass
        if owner is None and bootstrap and local and not configured:
            owner = "local:" + secrets.token_hex(24)
        if owner is None:
            return None, "Authentication required.", None
        new_cookie = None
        if bootstrap and (renew or not cookie.startswith("v1.") or cookie not in self.sessions or self.sessions[cookie][0] != owner):
            if len(self.sessions) >= 1024:
                self.sessions.pop(next(iter(self.sessions)))
            payload = json.dumps({"owner": owner, "expires": time.time() + SESSION_TTL}).encode()
            new_cookie = "v1." + self._codec(settings).encrypt(payload).decode()
            self.sessions[new_cookie] = (owner, now + SESSION_TTL)
        return owner, None, new_cookie
