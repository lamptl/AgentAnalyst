from __future__ import annotations

import asyncio
import random
import time
from typing import Dict
from urllib.parse import urlparse


class DomainRateLimiter:
    """Per-domain politeness delay and exponential backoff on 429/503 responses."""

    def __init__(self, base_delay_s: float = 1.0, max_delay_s: float = 60.0) -> None:
        self._base_delay = base_delay_s
        self._max_delay = max_delay_s
        self._last_request_at: Dict[str, float] = {}
        self._backoff_multiplier: Dict[str, float] = {}

    @staticmethod
    def _domain(url: str) -> str:
        return urlparse(url).netloc.lower()

    async def wait(self, url: str) -> None:
        domain = self._domain(url)
        mult = self._backoff_multiplier.get(domain, 1.0)
        target_delay = min(self._base_delay * mult, self._max_delay)
        if target_delay <= 0:
            return
        jitter = random.uniform(0.0, min(0.3, target_delay * 0.25))
        last = self._last_request_at.get(domain)
        if last is not None:
            elapsed = time.monotonic() - last
            remaining = (target_delay + jitter) - elapsed
            if remaining > 0:
                await asyncio.sleep(remaining)
        self._last_request_at[domain] = time.monotonic()

    def record_status(self, url: str, status_code: int | None) -> None:
        domain = self._domain(url)
        if status_code in (429, 503):
            current = self._backoff_multiplier.get(domain, 1.0)
            self._backoff_multiplier[domain] = min(current * 2.0, 16.0)
        elif status_code and 200 <= status_code < 400:
            self._backoff_multiplier[domain] = 1.0
