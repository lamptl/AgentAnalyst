from __future__ import annotations

import json
import hashlib
import os
import shutil
import tempfile
import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from scraper_agent.config.settings import Settings, get_settings


class SessionVault:
    """Encrypted storage for Playwright storage_state (cookies & localStorage) per domain."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._settings.ensure_dirs()
        self._profiles_dir = self._settings.data_dir / "profiles"
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        if self._settings.vault_key:
            return self._settings.vault_key.encode("utf-8")
        key_file = self._settings.data_dir / ".vault.key"
        if key_file.exists():
            return key_file.read_bytes().strip()
        key = Fernet.generate_key()
        fd, temporary = tempfile.mkstemp(dir=self._settings.data_dir, prefix=".key-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(key)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, key_file)  # Publish a complete key without overwriting another creator.
            except FileExistsError:
                pass
            return key_file.read_bytes().strip()
        finally:
            Path(temporary).unlink(missing_ok=True)

    @staticmethod
    def normalize_profile_name(name_or_url: str) -> str:
        value = urlparse(name_or_url).netloc if "://" in name_or_url else name_or_url
        value = value.lower()
        if re.fullmatch(r"[a-z0-9][a-z0-9._-]*", value) and ".." not in value:
            return value
        slug = re.sub(r"[^a-z0-9._-]", "_", value).strip("._-") or "profile"
        return f"{slug[:80]}_{hashlib.sha256(value.encode()).hexdigest()[:12]}"

    def _profile_path(self, profile_name: str) -> Path:
        safe = self.normalize_profile_name(profile_name)
        return self._profiles_dir / f"{safe}.enc"

    def has_profile(self, profile_name: str) -> bool:
        return self._profile_path(profile_name).exists()

    def list_profiles(self) -> List[str]:
        return sorted(p.stem for p in self._profiles_dir.glob("*.enc"))

    def save_storage_state(self, profile_name: str, storage_state: Dict[str, Any]) -> Path:
        path = self._profile_path(profile_name)
        raw = json.dumps(storage_state, ensure_ascii=False).encode("utf-8")
        encrypted = self._fernet.encrypt(raw)
        fd, temporary = tempfile.mkstemp(dir=self._profiles_dir, prefix=".profile-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encrypted)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return path

    def load_storage_state(self, profile_name: str) -> Optional[Dict[str, Any]]:
        path = self._profile_path(profile_name)
        if not path.exists():
            return None
        try:
            decrypted = self._fernet.decrypt(path.read_bytes())
            return json.loads(decrypted.decode("utf-8"))
        except (InvalidToken, json.JSONDecodeError):
            return None

    def load_merged_storage_state(self, profile_names: List[str]) -> Optional[Dict[str, Any]]:
        """Explicit ordered merge; the first profile wins. Crawl jobs load only their selected account."""
        cookies_by_key: Dict[tuple, Dict[str, Any]] = {}
        origins_by_origin: Dict[str, Dict[str, Any]] = {}
        found_any = False

        for name in profile_names:
            state = self.load_storage_state(name)
            if not state:
                continue
            found_any = True
            for c in state.get("cookies", []):
                key = (c.get("domain"), c.get("path"), c.get("name"))
                cookies_by_key.setdefault(key, c)
            for o in state.get("origins", []):
                orig = o.get("origin")
                if orig:
                    origins_by_origin.setdefault(orig, o)

        if not found_any:
            return None
        return {
            "cookies": list(cookies_by_key.values()),
            "origins": list(origins_by_origin.values()),
        }

    def _purge_legacy_runtime(self) -> bool:
        legacy = self._settings.data_dir / "browser_profiles"
        existed = legacy.exists() or legacy.is_symlink()
        if legacy.is_symlink():
            legacy.unlink()
        elif legacy.exists():
            shutil.rmtree(legacy)
        # Old versions used an ambiguous shared cache; logout invalidates it too.
        from scraper_agent.crawler.cache import CrawlCache
        CrawlCache(self._settings).clear()
        return existed

    def delete_profile(self, profile_name: str) -> bool:
        path = self._profile_path(profile_name)
        existed = path.exists()
        path.unlink(missing_ok=True)
        return self._purge_legacy_runtime() or existed

    def clear_all_profiles(self) -> int:
        count = 0
        for p in self._profiles_dir.glob("*.enc"):
            p.unlink()
            count += 1
        self._purge_legacy_runtime()
        return count
