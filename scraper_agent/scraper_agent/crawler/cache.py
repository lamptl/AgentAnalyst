from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from scraper_agent.config.settings import Settings, get_settings


class CrawlCache:
    """SQLite cache for fetched page HTML/Markdown and learned deterministic CSS selectors."""

    def __init__(self, settings: Optional[Settings] = None, ttl_seconds: int = 3600) -> None:
        self._settings = settings or get_settings()
        self._settings.ensure_dirs()
        self._db_path: Path = self._settings.data_dir / "cache.db"
        self._ttl = ttl_seconds
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self._db_path))
        connection.execute("PRAGMA secure_delete=ON")
        return connection

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS page_cache (
                    url_hash TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    html TEXT NOT NULL,
                    markdown TEXT NOT NULL,
                    status_code INTEGER,
                    created_at REAL NOT NULL,
                    final_url TEXT
                )
                """
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(page_cache)")}
            if "final_url" not in columns:
                conn.execute("DELETE FROM page_cache")  # Legacy entries may contain authenticated data.
                conn.execute("ALTER TABLE page_cache ADD COLUMN final_url TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS selector_cache (
                    pattern_key TEXT PRIMARY KEY,
                    selector_spec TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )

    @staticmethod
    def _hash_url(url: str, profile_name: Optional[str] = None) -> str:
        raw = f"v2:{profile_name or 'public'}:{url}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _pattern_key(url: str, prompt: str) -> str:
        from urllib.parse import parse_qsl, urlencode

        parsed = urlparse(url)
        filtered_qs = [
            (k, v)
            for k, v in sorted(parse_qsl(parsed.query))
            if k.lower() not in {"page", "p", "offset", "cursor"}
        ]
        base = f"{parsed.netloc}:{parsed.path}?{urlencode(filtered_qs)}:{prompt.strip().lower()}"
        return hashlib.sha256(base.encode("utf-8")).hexdigest()

    def get_page(self, url: str, profile_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
        key = self._hash_url(url, profile_name=profile_name)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT html, markdown, status_code, created_at, final_url FROM page_cache WHERE url_hash = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        html, markdown, status_code, created_at, final_url = row
        if time.time() - created_at > self._ttl:
            return None
        return {"html": html, "markdown": markdown, "status_code": status_code,
                "final_url": final_url or url, "fetched_at": created_at}

    def set_page(
        self,
        url: str,
        html: str,
        markdown: str,
        status_code: Optional[int],
        profile_name: Optional[str] = None,
        final_url: Optional[str] = None,
    ) -> None:
        key = self._hash_url(url, profile_name=profile_name)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO page_cache (url_hash, url, html, markdown, status_code, created_at, final_url)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (key, url, html, markdown, status_code, time.time(), final_url or url),
            )

    def delete_page(self, url: str, profile_name: Optional[str] = None) -> None:
        key = self._hash_url(url, profile_name=profile_name)
        with self._connect() as conn:
            conn.execute("DELETE FROM page_cache WHERE url_hash = ?", (key,))

    def get_selector_spec(self, url: str, prompt: str) -> Optional[Dict[str, Any]]:
        key = self._pattern_key(url, prompt)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT selector_spec, created_at FROM selector_cache WHERE pattern_key = ?",
                (key,),
            ).fetchone()
        if not row:
            return None
        spec_raw, created_at = row
        if time.time() - created_at > self._ttl * 24:
            return None
        try:
            return json.loads(spec_raw)
        except json.JSONDecodeError:
            return None

    def set_selector_spec(self, url: str, prompt: str, spec: Dict[str, Any]) -> None:
        key = self._pattern_key(url, prompt)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO selector_cache (pattern_key, selector_spec, created_at)
                VALUES (?, ?, ?)
                """,
                (key, json.dumps(spec, ensure_ascii=False), time.time()),
            )

    def clear(self, pages: bool = True, selectors: bool = True) -> Dict[str, int]:
        deleted_pages = 0
        deleted_selectors = 0
        with self._connect() as conn:
            if pages:
                cur = conn.execute("DELETE FROM page_cache")
                deleted_pages = cur.rowcount or 0
            if selectors:
                cur = conn.execute("DELETE FROM selector_cache")
                deleted_selectors = cur.rowcount or 0
        return {"pages": deleted_pages, "selectors": deleted_selectors}
