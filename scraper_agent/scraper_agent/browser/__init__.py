"""Browser management and page interaction utilities."""

from scraper_agent.browser.ax_tree import extract_interactive_elements, get_pagination_candidates
from scraper_agent.browser.manager import BrowserManager

__all__ = [
    "BrowserManager",
    "extract_interactive_elements",
    "get_pagination_candidates",
]
