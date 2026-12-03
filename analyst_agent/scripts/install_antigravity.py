#!/usr/bin/env python3
"""Install analyst-agent Skill and MCP Server into Google Antigravity (~/.gemini/config/)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


def _resolve_analyst_bin(repo_root: Path) -> Path:
    candidates = [
        repo_root / ".venv" / "bin" / "analyst-agent",
        repo_root.parent / ".venv" / "bin" / "analyst-agent",
        repo_root.parent / "scraper_agent" / ".venv" / "bin" / "analyst-agent",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    which_bin = shutil.which("analyst-agent")
    if which_bin:
        return Path(which_bin).resolve()
    searched = "\n  - ".join(str(p) for p in candidates)
    raise SystemExit(
        "Could not find 'analyst-agent' executable. Checked:\n"
        f"  - {searched}\n"
        "Install the workspace packages first (see root README.md) and re-run this script."
    )


def install_for_antigravity() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    venv_bin = _resolve_analyst_bin(repo_root)
    skill_src = repo_root / "skills" / "data-analyst-agent"

    gemini_cfg_dir = Path.home() / ".gemini" / "config"
    skills_dir = gemini_cfg_dir / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)

    # 1. Symlink global Antigravity skills (both data-analyst-agent and isolated-bugfix)
    for skill_name in ("data-analyst-agent", "isolated-bugfix"):
        src = repo_root / "skills" / skill_name
        if not src.exists():
            continue
        skill_dest = skills_dir / skill_name
        if skill_dest.is_symlink():
            skill_dest.unlink()
        if not skill_dest.exists():
            skill_dest.symlink_to(src)
        print(f"[OK] Linked Antigravity Skill: {skill_dest} -> {src}")

    # 2. Register MCP server in ~/.gemini/config/mcp_config.json
    mcp_cfg_file = gemini_cfg_dir / "mcp_config.json"
    if mcp_cfg_file.exists():
        try:
            mcp_data = json.loads(mcp_cfg_file.read_text(encoding="utf-8"))
        except Exception:
            mcp_data = {}
    else:
        mcp_data = {}

    mcp_servers = mcp_data.setdefault("mcpServers", {})
    mcp_servers["data-analyst-agent"] = {
        "command": str(venv_bin),
        "args": ["mcp"],
    }
    mcp_cfg_file.write_text(json.dumps(mcp_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[OK] Registered 'data-analyst-agent' MCP Server in {mcp_cfg_file}")
    print("Active MCP servers:", list(mcp_servers.keys()))


if __name__ == "__main__":
    install_for_antigravity()
