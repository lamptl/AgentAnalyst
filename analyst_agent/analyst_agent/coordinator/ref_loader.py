from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional
import os

from analyst_agent.config.models import ReferenceProjectContext


class ReferenceProjectLoader:
    """
    Loads context from a Reference Project (either a local repo/folder, a spec file, or an inline description)
    so the Coordinator and Improvement Specialist can perform direct Gap Analysis against scraped data.
    """

    _DOC_CANDIDATES = ("README.md", "README.rst", "README.txt", "SPEC.md", "ARCHITECTURE.md", "docs/README.md")
    _MANIFEST_CANDIDATES = ("pyproject.toml", "package.json", "requirements.txt", "Cargo.toml", "go.mod", "pubspec.yaml")
    _IGNORE_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build", "outputs"}

    @classmethod
    def load(
        cls,
        reference_path: Optional[str] = None,
        reference_description: Optional[str] = None,
        related_locations: Optional[List[str]] = None,
    ) -> Optional[ReferenceProjectContext]:
        if not reference_path and not reference_description:
            return None

        if reference_path:
            p = Path(reference_path).expanduser()
            if p.exists():
                if p.is_file():
                    content = p.read_text(encoding="utf-8", errors="ignore")[:6000]
                    return ReferenceProjectContext(
                        name=p.stem,
                        path_or_url=str(p.resolve()),
                        summary=reference_description or content[:800],
                        key_features=cls._extract_markdown_bullets(content)[:15],
                        key_files=[p.name],
                        raw_excerpts={p.name: content[:3000]},
                    )
                if p.is_dir():
                    context = cls._load_directory(p, extra_description=reference_description)
                    cls._load_related_sources(p.resolve(), related_locations or [], context)
                    return context

        # Fallback: inline description only
        return ReferenceProjectContext(
            name="Inline Reference Project",
            path_or_url=reference_path,
            summary=reference_description or f"Reference project at {reference_path}",
            key_features=cls._extract_markdown_bullets(reference_description or "")[:15],
        )

    @classmethod
    def _load_directory(cls, root: Path, extra_description: Optional[str] = None) -> ReferenceProjectContext:
        excerpts: Dict[str, str] = {}
        tech_stack: List[str] = []
        features: List[str] = []

        # 1. Read documentation files
        for doc_rel in cls._DOC_CANDIDATES:
            doc_path = root / doc_rel
            if doc_path.exists() and doc_path.is_file() and not doc_path.is_symlink() and doc_path.resolve().is_relative_to(root.resolve()):
                text = doc_path.read_text(encoding="utf-8", errors="ignore")
                excerpts[doc_rel] = text[:3500]
                features.extend(cls._extract_markdown_bullets(text))

        # 2. Read manifests to detect tech stack
        for man_rel in cls._MANIFEST_CANDIDATES:
            man_path = root / man_rel
            if man_path.exists() and man_path.is_file() and not man_path.is_symlink() and man_path.resolve().is_relative_to(root.resolve()):
                text = man_path.read_text(encoding="utf-8", errors="ignore")
                excerpts[man_rel] = text[:2000]
                tech_stack.extend(cls._detect_stack_from_manifest(man_rel, text))

        # 3. Collect source paths; assets and local configuration are not source evidence.
        key_files: List[str] = []
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in cls._IGNORE_DIRS and not d.startswith(".")
                             and not (Path(current) / d).is_symlink())
            if len(Path(current).relative_to(root).parts) >= 2:
                dirs[:] = []
            for name in sorted(files):
                item = Path(current) / name
                if not name.startswith(".") and not item.is_symlink() and item.suffix in {".py", ".dart", ".js", ".ts", ".tsx", ".jsx", ".swift", ".kt", ".java", ".rs", ".go"}:
                    key_files.append(str(item.relative_to(root)))
                if len(key_files) >= 40:
                    break
            if len(key_files) >= 40:
                break

        readme_text = next(iter(excerpts.values()), "")
        summary_parts = []
        if extra_description:
            summary_parts.append(extra_description.strip())
        if readme_text:
            first_para = re.sub(r"\s+", " ", readme_text[:600]).strip()
            summary_parts.append(first_para)

        seen_feat = set()
        unique_features = []
        for f in features:
            if f not in seen_feat:
                seen_feat.add(f)
                unique_features.append(f)

        return ReferenceProjectContext(
            name=root.name,
            path_or_url=str(root.resolve()),
            summary=" | ".join(summary_parts) or f"Local project '{root.name}'",
            tech_stack=sorted(set(tech_stack)),
            key_features=unique_features[:20],
            key_files=key_files,
            raw_excerpts=excerpts,
        )

    @classmethod
    def _load_related_sources(cls, root: Path, locations: List[str], context: ReferenceProjectContext) -> None:
        """Read bounded source excerpts only inside the approved reference root, without symlinks."""
        requested = {}
        package_names = {root.name}
        package_name = re.search(r"(?m)^name:\s*['\"]?([\w-]+)", context.raw_excerpts.get("pubspec.yaml", ""))
        if package_name:
            package_names.add(package_name.group(1))
        for location in locations[:200]:
            clean = re.sub(r":\d+(?::\d+)?$", "", location)
            if clean.startswith("package:"):
                clean = clean[len("package:"):]
            parts = Path(clean).parts
            if not parts or any(part.startswith(".") or part == ".." for part in parts):
                continue
            if Path(clean).suffix not in {".dart", ".py", ".js", ".ts", ".tsx", ".jsx", ".swift", ".kt", ".java", ".rs", ".go"}:
                continue
            requested.setdefault(Path(clean).name, []).append((location, clean))
        scanned = 0
        for current, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in cls._IGNORE_DIRS and not d.startswith(".")
                             and not (Path(current) / d).is_symlink())
            if len(Path(current).relative_to(root).parts) >= 12:
                dirs[:] = []
            for name in sorted(files):
                scanned += 1
                if scanned > 12000:
                    return
                path = Path(current) / name
                if name not in requested or path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root) or path.stat().st_size > 512000:
                    continue
                relative = str(path.relative_to(root))
                matches = [(location, clean) for location, clean in requested[name]
                           if relative == clean or relative.endswith('/' + clean)
                           or ('/' in clean and clean.split('/', 1)[0] in package_names and relative == 'lib/' + clean.split('/', 1)[1])
                           or ('/lib/' in relative and relative.split('/lib/', 1)[1] == clean.split('/', 1)[-1]
                               and clean.split('/', 1)[0] in Path(relative).parts)]
                # A basename alone is sufficient only for a basename-only request.
                matches += [(location, clean) for location, clean in requested[name] if '/' not in clean]
                if not matches or len(context.source_code_excerpts) >= 25:
                    continue
                try:
                    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    continue
                indices = set()
                for location, clean in matches:
                    match = re.search(r":(\d+)(?::\d+)?$", location)
                    center = int(match.group(1)) - 1 if match else 0
                    indices.update(range(max(0, center - 20), min(len(lines), center + 35)))
                    context.source_matches.setdefault(location, []).append(relative)
                if not indices:
                    indices.update(range(min(len(lines), 40)))
                context.source_code_excerpts[relative] = '\n'.join(f"{i + 1}: {lines[i]}" for i in sorted(indices)[:150])[:6000]
                if relative not in context.key_files:
                    context.key_files.append(relative)

    @staticmethod
    def _extract_markdown_bullets(text: str) -> List[str]:
        bullets: List[str] = []
        for line in text.splitlines():
            s = line.strip()
            if s.startswith(("- ", "* ")) and len(s) > 8:
                clean = re.sub(r"[`*_]+", "", s[2:]).strip()
                if clean:
                    bullets.append(clean[:140])
        return bullets

    @staticmethod
    def _detect_stack_from_manifest(filename: str, content: str) -> List[str]:
        detected: List[str] = []
        if filename == "pyproject.toml" or filename == "requirements.txt":
            detected.append("Python")
            for pkg in ("fastapi", "playwright", "litellm", "pydantic", "typer", "django", "flask", "sqlalchemy", "pandas"):
                if pkg in content.lower():
                    detected.append(pkg)
        elif filename == "package.json":
            detected.append("Node.js/JavaScript")
            try:
                data = json.loads(content)
                deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
                for pkg in ("react", "next", "vue", "tailwindcss", "typescript", "vite", "express"):
                    if pkg in deps:
                        detected.append(pkg)
            except Exception:
                pass
        elif filename == "pubspec.yaml":
            detected.append("Dart")
            if re.search(r"(?m)^\s+sdk:\s*flutter\s*$", content):
                detected.append("Flutter")
            for package in ("flutter_bloc", "get_it", "firebase_crashlytics", "get"):
                if re.search(r"(?m)^\s*" + re.escape(package) + r"\s*:", content):
                    detected.append(package)
        return detected
