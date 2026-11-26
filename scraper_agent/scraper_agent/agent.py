from __future__ import annotations

from typing import Optional

from scraper_agent.auth.hitl import AuthCallback
from scraper_agent.config.models import CrawlJobRequest, CrawlReport
from scraper_agent.config.settings import Settings, get_settings
from scraper_agent.crawler.orchestrator import CrawlOrchestrator, EventCallback
from scraper_agent.extractor.llm_extractor import LLMExtractor


class WebScrapingAgent:
    """High-level AI Web Scraping Agent designed for CLI, Web UI, and external AI/MCP integration."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        auth_callback: Optional[AuthCallback] = None,
        event_callback: Optional[EventCallback] = None,
        llm_extractor: Optional[LLMExtractor] = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._orchestrator = CrawlOrchestrator(
            settings=self._settings,
            auth_callback=auth_callback,
            event_callback=event_callback,
            llm_extractor=llm_extractor,
        )

    async def run(self, request: CrawlJobRequest, job_id: Optional[str] = None) -> CrawlReport:
        """Execute a scraping job end-to-end and return a structured CrawlReport."""
        return await self._orchestrator.run(request, job_id=job_id)
