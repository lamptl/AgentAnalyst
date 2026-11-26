"""Encoding and filesystem boundaries shared by HTTP and report producers."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit


def script_json(value: Any) -> str:
    """JSON embedded in HTML must never contain a literal HTML tag delimiter."""
    return (json.dumps(value, ensure_ascii=False, allow_nan=False)
            .replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def safe_source_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() in {"http", "https", "file"} and not any(ord(c) < 32 for c in value):
            return value
    except ValueError:
        pass
    return "#"


def allowed_path(value: str, roots: Iterable[Path]) -> Path:
    target = Path(value).expanduser().resolve()
    for root in roots:
        resolved_root = root.expanduser().resolve()
        try:
            relative = target.relative_to(resolved_root)
        except ValueError:
            continue
        if any(part.startswith(".") for part in relative.parts):
            break
        return target
    raise PermissionError("Path is outside the configured allowed directories or is hidden.")
