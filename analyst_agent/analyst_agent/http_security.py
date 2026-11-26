"""Local browser sessions, optional deployment credentials and origin protection."""
from __future__ import annotations

import base64
import ipaddress
import secrets
from typing import Any
from urllib.parse import urlsplit

COOKIE_NAME = "analyst_session"
SESSION_TOKEN = secrets.token_urlsafe(32)
ARTIFACT_CSP = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; "
    "style-src 'unsafe-inline'; img-src data: https:; connect-src 'none'; form-action 'none'; "
    "base-uri 'none'; frame-ancestors 'none'"
)


def loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def valid_authorization(value: str, token: str) -> bool:
    if not token:
        return False
    scheme, _, credential = value.partition(" ")
    if scheme.lower() == "basic":
        try:
            credential = base64.b64decode(credential, validate=True).decode().split(":", 1)[1]
        except (ValueError, UnicodeError, IndexError):
            return False
    elif scheme.lower() != "bearer":
        return False
    return secrets.compare_digest(credential.encode(), token.encode())


def access_error(connection: Any, settings: Any, bootstrap: bool = False) -> str:
    try:
        host = connection.url.hostname
    except ValueError:
        return "Untrusted Host header."
    if host not in settings.allowed_hosts:
        return "Untrusted Host header."
    origin = connection.headers.get("origin")
    scheme = "https" if connection.url.scheme in ("https", "wss") else "http"
    if origin:
        try:
            parsed = urlsplit(origin)
        except ValueError:
            return "Cross-origin access is not allowed."
        if parsed.scheme != scheme or parsed.netloc != connection.headers.get("host"):
            return "Cross-origin access is not allowed."
    if connection.headers.get("sec-fetch-site") == "cross-site":
        return "Cross-site access is not allowed."
    token = settings.api_token.get_secret_value() if settings.api_token else ""
    local = bool(connection.client and loopback(connection.client.host))
    if not token and not local:
        return "Remote access requires ANALYST_API_TOKEN."
    if valid_authorization(connection.headers.get("authorization", ""), token):
        return ""
    cookie = connection.cookies.get(COOKIE_NAME, "")
    if cookie and secrets.compare_digest(cookie.encode(), SESSION_TOKEN.encode()):
        return ""
    if bootstrap and local and not token:
        return ""
    return "Authentication required. Open the workbench locally or supply the configured API token."
