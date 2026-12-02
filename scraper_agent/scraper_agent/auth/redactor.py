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
            for database in entry.get("indexedDB", []):
                for store in database.get("stores", []):
                    auth_store = any(word in (database.get("name", "") + store.get("name", "")).lower()
                                     for word in ("auth", "token", "session"))
                    for record in store.get("records", []):
                        self._register_stored_secrets(record.get("value"), auth_store)

    def _register_stored_secrets(self, value: Any, sensitive: bool = False) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                is_sensitive = sensitive or any(word in str(key).lower() for word in ("token", "secret", "password", "authorization"))
                self._register_stored_secrets(item, is_sensitive)
        elif isinstance(value, list):
            for item in value:
                self._register_stored_secrets(item, sensitive)
        elif sensitive and isinstance(value, str) and len(value) >= 8:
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
