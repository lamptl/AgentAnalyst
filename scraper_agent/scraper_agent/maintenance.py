"""Explicit storage maintenance for a caller's configured scraper vault."""
from typing import Dict

from scraper_agent.auth.vault import SessionVault
from scraper_agent.config.settings import Settings
from scraper_agent.crawler.cache import CrawlCache


def clear_scraper_storage(settings: Settings) -> Dict[str, int]:
    cache = CrawlCache(settings)
    deleted = cache.clear()
    profiles = SessionVault(settings).clear_all_profiles()
    return {'profiles': profiles, 'cache_pages': deleted['pages'], 'cache_selectors': deleted['selectors']}
