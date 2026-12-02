"""Persist provider preferences, never provider credentials."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class ConnectionPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    provider: Literal["codex", "gemini", "legacy", "none"] = "legacy"
    model: Optional[str] = Field(default=None, max_length=160, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$")


def config_dir() -> Path:
    override = os.environ.get("AGENT_AI_CONFIG_DIR")
    if override:
        return Path(override).expanduser().resolve()
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "scraper_agent/pyproject.toml").is_file():
        return checkout / ".agent_ai"
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "agent-workbench"


def read_preference() -> ConnectionPreference:
    path = config_dir() / "connection.json"
    try:
        if path.stat().st_size > 8192:
            raise ValueError("Oversized connection preferences")
        return ConnectionPreference.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ConnectionPreference()
    except (OSError, ValueError):
        # A damaged selection must not silently enable a different, billed provider.
        return ConnectionPreference(provider="none")


def save_preference(preference: ConnectionPreference) -> None:
    directory = config_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".connection-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(preference.model_dump_json(indent=2) + "\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, directory / "connection.json")
    finally:
        if os.path.exists(name):
            os.unlink(name)


def primary_model() -> Optional[str]:
    preference = read_preference()
    prefixes = {"codex": "codex/", "gemini": "antigravity/"}
    prefix = prefixes.get(preference.provider)
    return prefix + (preference.model or "auto") if prefix else None


def uses_codex(model: Optional[str]) -> bool:
    return bool(model and model.startswith("codex/"))


def uses_account_model(model: Optional[str]) -> bool:
    return bool(model and model.startswith(("codex/", "antigravity/")))


def select_model(requested: Optional[str], default: Optional[str]) -> str:
    """A saved account connection takes precedence over stale API model fields."""
    selected = primary_model()
    if selected:
        return requested if requested and requested.split("/", 1)[0] == selected.split("/", 1)[0] else selected
    return requested or default or "gemini/gemini-2.5-flash"


def codex_model(model: str) -> Optional[str]:
    if not uses_codex(model):
        raise ValueError("Expected a Codex model")
    value = model.removeprefix("codex/")
    ConnectionPreference(provider="codex", model=value)
    return None if value == "auto" else value
