from __future__ import annotations

import base64
import html
import json
import urllib.parse
from typing import Any, Iterable, Set


class SecretRedactor:
    """Apply the same credential boundary to logs, provider inputs and stored outputs."""

    SENSITIVE_KEYS = {"password", "totp_secret", "authorization", "proxy-authorization", "cookie",
                      "set-cookie", "api_key", "access_token", "refresh_token", "secret"}

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets: Set[str] = set()
        for secret in secrets:
            self.add_secret(secret)

    @property
    def secrets(self) -> Set[str]:
        return set(self._secrets)

    def add_secret(self, secret: str) -> None:
        if not secret:
            return
        self._secrets.update({secret, urllib.parse.quote(secret, safe=""), urllib.parse.quote_plus(secret),
                              html.escape(secret), json.dumps(secret)[1:-1],
                              base64.b64encode(secret.encode()).decode()})
        if secret.lower().startswith("bearer "):
            self.add_secret(secret[7:])

    def add_storage_state(self, state: dict) -> None:
        for cookie in state.get("cookies", []):
            value = str(cookie.get("value") or "")
            if len(value) >= 8:
                self.add_secret(value)
        for entry in state.get("origins", []):
            for pair in entry.get("localStorage", []):
                value = str(pair.get("value") or "")
                if len(value) >= 8 and any(word in pair.get("name", "").lower() for word in ("token", "secret", "auth", "session", "key")):
                    self.add_secret(value)

    def redact(self, text: str) -> str:
        for secret in sorted(self._secrets, key=len, reverse=True):
            text = text.replace(secret, "<REDACTED>")
        return text

    def redact_data(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact(value)
        if isinstance(value, dict):
            return {key: "<REDACTED>" if str(key).lower() in self.SENSITIVE_KEYS else self.redact_data(item)
                    for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.redact_data(item) for item in value]
        return value
