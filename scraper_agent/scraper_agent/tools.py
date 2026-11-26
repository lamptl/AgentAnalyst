from __future__ import annotations

from typing import Any, Dict, List, Optional

from scraper_agent.agent import WebScrapingAgent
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


def get_agent_tool_schemas() -> List[Dict[str, Any]]:
    """Return OpenAI/Gemini/MCP-compatible tool definitions for integrating into other AI agents."""
    return [
        {
            "type": "function",
            "function": {
                "name": "scrape_web_with_ai",
                "description": (
                    "Scrape structured data from one or more web URLs using an AI browser agent. "
                    "Supports pagination, timeouts, item limits, saved auth profiles, and returns a full report."
                ),
                "parameters": CrawlJobRequest.model_json_schema(),
            },
        }
    ]


async def scrape_web_tool(
    urls: List[str],
    prompt: str = "Extract main content",
    extract_mode: str = "auto",
    css_selectors: Optional[Dict[str, Any]] = None,
    max_pages: int = 5,
    max_items: Optional[int] = None,
    total_timeout_s: int = 300,
    pagination_mode: str = "auto",
    url_pattern: Optional[str] = None,
    auth_mode: str = "auto",
    profile_name: Optional[str] = None,
    headless: bool = True,
    auth_allowed_origins: Optional[List[str]] = None,
    allow_empty: bool = False,
) -> Dict[str, Any]:
    """Tool-callable entrypoint returning JSON-serializable report dict for external AI agents."""
    req = CrawlJobRequest(
        urls=urls,  # type: ignore[arg-type]
        auth=AuthConfig(mode=AuthMode(auth_mode), profile_name=profile_name, allowed_origins=auth_allowed_origins or []),
        pagination=PaginationConfig(
            mode=PaginationMode(pagination_mode),
            url_pattern=url_pattern,
        ),
        params=CrawlParams(
            max_pages=max_pages,
            max_items=max_items,
            total_timeout_s=total_timeout_s,
            headless=headless,
        ),
        extraction=ExtractionConfig(
            mode=ExtractionMode(extract_mode),
            prompt=prompt,
            css_selectors=css_selectors,
            allow_empty=allow_empty,
        ),
    )
    agent = WebScrapingAgent()
    report = await agent.run(req)
    return report.model_dump(mode="json")
