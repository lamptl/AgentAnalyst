from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Dict

from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.models import (
    AuthConfig,
    AuthMode,
    CrawlJobRequest,
    CrawlParams,
    ExtractionConfig,
    ExtractionMode,
    PaginationConfig,
    PaginationMode,
)
from scraper_agent.tools import scrape_web_tool

SERVER_INFO = {
    "name": "web-scraper-agent",
    "version": "0.1.0",
}
PROTOCOL_VERSION = "2024-11-05"


def _tool_definitions() -> list[Dict[str, Any]]:
    return [
        {
            "name": "scrape_web_with_ai",
            "description": (
                "Scrape structured data from web URL(s) using an AI browser agent (Playwright + LiteLLM/Gemini). "
                "Supports pagination, timeouts, item limits, saved auth profiles, and returns extracted items + report paths."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "urls": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of target URLs to scrape.",
                    },
                    "prompt": {
                        "type": "string",
                        "default": "Extract main content",
                        "description": "Natural language description of the data to extract (optional for markdown_only/css).",
                    },
                    "extract_mode": {
                        "type": "string",
                        "enum": [m.value for m in ExtractionMode],
                        "default": "auto",
                        "description": "Extraction mode: 'auto' (uses LLM if key exists, else markdown_only), 'markdown_only' (0 API key), 'css' (0 API key), or 'llm'.",
                    },
                    "css_selectors": {
                        "type": ["object", "null"],
                        "default": None,
                        "description": "Optional CSS selector spec {base_selector, fields: [{name, selector, attribute}]} for 0-token extraction.",
                    },
                    "max_pages": {"type": "integer", "default": 5, "minimum": 1},
                    "max_items": {"type": ["integer", "null"], "default": None},
                    "total_timeout_s": {"type": "integer", "default": 300, "minimum": 5},
                    "pagination_mode": {
                        "type": "string",
                        "enum": [m.value for m in PaginationMode],
                        "default": "auto",
                    },
                    "url_pattern": {"type": ["string", "null"], "default": None},
                    "auth_mode": {
                        "type": "string",
                        "enum": [m.value for m in AuthMode],
                        "default": "auto",
                    },
                    "profile_name": {
                        "type": ["string", "null"],
                        "default": None,
                        "description": "Optional profile name to isolate sessions for multi-user runs.",
                    },
                    "headless": {"type": "boolean", "default": True},
                    "auth_allowed_origins": {"type": "array", "items": {"type": "string"}, "default": [], "description": "Explicit additional trusted origins for SSO/navigation."},
                    "allow_empty": {"type": "boolean", "default": False},
                },
                "required": ["urls"],
            },
        },
        {
            "name": "list_auth_profiles",
            "description": "List saved encrypted authentication session profiles (domains).",
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "delete_auth_profile",
            "description": "Delete a saved encrypted authentication profile by domain/name.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "profile_name": {"type": "string"},
                },
                "required": ["profile_name"],
            },
        },
    ]


async def handle_mcp_request(request: Dict[str, Any]) -> Dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 MCP message and return a response (or None for notifications)."""
    req_id = request.get("id")
    method = request.get("method", "")
    params = request.get("params") or {}

    # Notifications have no id and expect no response
    if req_id is None:
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _tool_definitions()}
        elif method == "tools/call":
            tool_name = params.get("name")
            args = params.get("arguments") or {}
            if tool_name == "scrape_web_with_ai":
                report = await scrape_web_tool(
                    urls=args["urls"],
                    prompt=args.get("prompt", "Extract main content"),
                    extract_mode=args.get("extract_mode", "auto"),
                    css_selectors=args.get("css_selectors"),
                    max_pages=args.get("max_pages", 5),
                    max_items=args.get("max_items"),
                    total_timeout_s=args.get("total_timeout_s", 300),
                    pagination_mode=args.get("pagination_mode", "auto"),
                    url_pattern=args.get("url_pattern"),
                    auth_mode=args.get("auth_mode", "auto"),
                    profile_name=args.get("profile_name"),
                    headless=args.get("headless", True),
                    auth_allowed_origins=args.get("auth_allowed_origins") or [],
                    allow_empty=args.get("allow_empty", False),
                )
                result = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(report, ensure_ascii=False, indent=2),
                        }
                    ]
                }
            elif tool_name == "list_auth_profiles":
                profiles = SessionVault().list_profiles()
                result = {
                    "content": [{"type": "text", "text": json.dumps({"profiles": profiles})}]
                }
            elif tool_name == "delete_auth_profile":
                deleted = SessionVault().delete_profile(args["profile_name"])
                result = {
                    "content": [{"type": "text", "text": json.dumps({"deleted": deleted})}]
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }

        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


async def _stdio_loop() -> None:
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue

        resp = await handle_mcp_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main() -> None:
    asyncio.run(_stdio_loop())


if __name__ == "__main__":
    main()
