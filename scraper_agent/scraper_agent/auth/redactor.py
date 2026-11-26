from __future__ import annotations

import base64
import urllib.parse
from typing import Iterable, Set


class SecretRedactor:
    """Redacts sensitive credentials and tokens from logs, HTML, and LLM inputs."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets: Set[str] = set()
        for secret in secrets:
            self.add_secret(secret)

    def add_secret(self, secret: str) -> None:
        if not secret or len(secret) < 3:
            return
        self._secrets.add(secret)
        self._secrets.add(urllib.parse.quote(secret, safe=""))
        try:
            b64 = base64.b64encode(secret.encode("utf-8")).decode("ascii")
            self._secrets.add(b64)
        except Exception:
            pass

    def redact(self, text: str) -> str:
        if not text or not self._secrets:
            return text
        result = text
        for secret in sorted(self._secrets, key=len, reverse=True):
            if secret in result:
                result = result.replace(secret, "<REDACTED>")
        return result
