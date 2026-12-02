"""Project access explicitly granted by the local workbench user."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def _store(settings):
    return settings.data_dir / ".reference-projects.json"


def reference_roots(settings):
    roots = [path.expanduser().resolve() for path in settings.allowed_reference_roots]
    path = _store(settings)
    try:
        if path.stat().st_size > 65536:
            return roots
        saved = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or saved.get("version") != 1:
            return roots
        projects = saved.get("projects")
        if not isinstance(projects, list) or len(projects) > 100:
            return roots
        for value in projects:
            if isinstance(value, str) and Path(value).is_absolute():
                target = Path(value).resolve()
                if target != Path(target.anchor) and target != Path.home() and not any(part.startswith(".") for part in target.parts):
                    roots.append(target)
    except (OSError, ValueError, RuntimeError):
        pass
    return list(dict.fromkeys(roots))


def grant_reference_project(settings, value):
    if not value.strip():
        raise ValueError("Enter the absolute path to your project folder.")
    target = Path(value.strip()).expanduser()
    if not target.is_absolute():
        raise ValueError("Use an absolute project path, such as /Users/you/Projects/my-app.")
    target = target.resolve(strict=True)
    if not target.is_dir():
        raise ValueError("Select a project folder, not a file.")
    if target == Path(target.anchor) or target == Path.home():
        raise ValueError("Select a specific project folder rather than your home or filesystem root.")
    if any(part.startswith(".") for part in target.parts):
        raise ValueError("Hidden directories cannot be added as reference projects.")
    # Check access before saving a grant that cannot be used.
    with os.scandir(target):
        pass
    roots = reference_roots(settings)
    if target in roots:
        return target
    configured = {path.expanduser().resolve() for path in settings.allowed_reference_roots}
    projects = [str(path) for path in roots if path not in configured]
    if len(projects) >= 100:
        raise ValueError("The saved project limit has been reached. Use configured reference roots for additional projects.")
    projects.append(str(target))
    settings.ensure_dirs()
    fd, filename = tempfile.mkstemp(prefix=".reference-projects-", dir=settings.data_dir)
    temporary = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"version": 1, "projects": projects}, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, _store(settings))
    finally:
        temporary.unlink(missing_ok=True)
    return target
