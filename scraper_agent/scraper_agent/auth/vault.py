from __future__ import annotations

import json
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
        key_file.write_bytes(key)
        key_file.chmod(0o600)
        return key

    @staticmethod
    def normalize_profile_name(name_or_url: str) -> str:
        if "://" in name_or_url:
            name_or_url = urlparse(name_or_url).netloc
        name_or_url = name_or_url.split(":")[0].lower()
        return re.sub(r"[^a-z0-9._-]", "_", name_or_url)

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
        path.write_bytes(encrypted)
        path.chmod(0o600)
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
        """Load and merge cookies and origins across multiple saved profiles (e.g. target + SSO domain)."""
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
                cookies_by_key[key] = c
            for o in state.get("origins", []):
                orig = o.get("origin")
                if orig:
                    origins_by_origin[orig] = o

        if not found_any:
            return None
        return {
            "cookies": list(cookies_by_key.values()),
            "origins": list(origins_by_origin.values()),
        }

    def delete_profile(self, profile_name: str) -> bool:
        path = self._profile_path(profile_name)
        if path.exists():
            path.unlink()
            return True
        return False

    def clear_all_profiles(self) -> int:
        count = 0
        for p in self._profiles_dir.glob("*.enc"):
            p.unlink()
            count += 1
        return count
