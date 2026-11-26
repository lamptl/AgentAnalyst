"""Configuration module."""

from scraper_agent.config.models import (
    AuthChallenge,
    AuthConfig,
    AuthMode,
    AuthResolution,
    CrawlJobRequest,
    CrawlParams,
    CrawlReport,
    ExtractionConfig,
    JobEvent,
    JobStatus,
    PageCrawlRecord,
    PaginationConfig,
    PaginationMode,
    TelemetryMetrics,
)
from scraper_agent.config.settings import Settings, get_settings

__all__ = [
    "AuthChallenge",
    "AuthConfig",
    "AuthMode",
    "AuthResolution",
    "CrawlJobRequest",
    "CrawlParams",
    "CrawlReport",
    "ExtractionConfig",
    "JobEvent",
    "JobStatus",
    "PageCrawlRecord",
    "PaginationConfig",
    "PaginationMode",
    "Settings",
    "TelemetryMetrics",
    "get_settings",
]
