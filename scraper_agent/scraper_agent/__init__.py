"""AI Web Browser Scraping Agent."""

from scraper_agent.config.models import (
    AuthChallenge,
    AuthConfig,
    AuthMode,
    AuthResolution,
    CrawlJobRequest,
    CrawlParams,
    CrawlReport,
    ExtractionConfig,
    PaginationConfig,
    PaginationMode,
)

__version__ = "0.1.0"

__all__ = [
    "AuthChallenge",
    "AuthConfig",
    "AuthMode",
    "AuthResolution",
    "CrawlJobRequest",
    "CrawlParams",
    "CrawlReport",
    "ExtractionConfig",
    "PaginationConfig",
    "PaginationMode",
]
