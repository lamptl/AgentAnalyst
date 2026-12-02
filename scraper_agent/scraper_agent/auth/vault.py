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


def load_or_create_vault_key(settings: Settings) -> bytes:
    """Atomically publish the installation key shared by encrypted, purpose-separated stores."""
    if settings.vault_key:
        return settings.vault_key.encode("utf-8")
    directory = settings.data_dir.expanduser()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    key_file = directory / ".vault.key"
    if key_file.exists():
        return key_file.read_bytes().strip()
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=".key-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(Fernet.generate_key())
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, key_file)
        except FileExistsError:
            pass
        return key_file.read_bytes().strip()
    finally:
        Path(temporary).unlink(missing_ok=True)


class SessionVault:
    """Encrypted storage for Playwright storage_state (cookies & localStorage) per domain."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._settings.ensure_dirs()
        self._profiles_dir = self._settings.data_dir / "profiles"
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        return load_or_create_vault_key(self._settings)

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
        self._write_encrypted(path, storage_state)
        return path

    def _write_encrypted(self, path: Path, value: Dict[str, Any]) -> None:
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        encrypted = self._fernet.encrypt(raw)
        fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".profile-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(encrypted)
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def _approvals_path(self, profile_name: str) -> Path:
        return self._settings.data_dir / 'origin_approvals' / self.normalize_profile_name(profile_name)

    def remember_origins(self, profile_name: str, source_url: str, origins: List[str]) -> None:
        from scraper_agent.browser.policy import origin
        source = origin(source_url)
        normalized = {origin(value) for value in origins}
        if any('*' in value for value in normalized):
            raise ValueError('Remembered approvals must be exact origins, not wildcards.')
        directory = self._approvals_path(profile_name)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Independent grant files avoid lost updates between simultaneous jobs.
        for target in normalized:
            key = hashlib.sha256((source + '\0' + target).encode()).hexdigest()
            self._write_encrypted(directory / (key + '.enc'), {'source': source, 'origin': target})

    def load_remembered_origins(self, profile_name: str, source_url: str) -> List[str]:
        from scraper_agent.browser.policy import origin
        source = origin(source_url)
        approved = set()
        for path in self._approvals_path(profile_name).glob('*.enc'):
            try:
                grant = json.loads(self._fernet.decrypt(path.read_bytes()))
                target = origin(grant['origin'])
                if grant['source'] == source and '*' not in target:
                    approved.add(target)
            except (InvalidToken, ValueError, KeyError, TypeError, AttributeError, FileNotFoundError):
                continue
        return sorted(approved)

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
        approvals = self._approvals_path(profile_name)
        if approvals.is_symlink():
            approvals.unlink()
            existed = True
        elif approvals.exists():
            shutil.rmtree(approvals)
            existed = True
        return self._purge_legacy_runtime() or existed

    def clear_all_profiles(self) -> int:
        count = 0
        for p in self._profiles_dir.glob("*.enc"):
            p.unlink()
            count += 1
        approvals = self._settings.data_dir / 'origin_approvals'
        if approvals.is_symlink():
            approvals.unlink()
        elif approvals.exists():
            shutil.rmtree(approvals)
        self._purge_legacy_runtime()
        return count
