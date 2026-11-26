from __future__ import annotations

import re
from bs4 import BeautifulSoup
import html2text


STRIP_TAGS = ("script", "style", "noscript", "svg", "iframe", "template")
NOISE_SELECTORS = (
    "header",
    "footer",
    "nav",
    ".cookie-banner",
    ".advertisement",
    "[role='banner']",
    "[role='navigation']",
)


def clean_html(html: str, strip_layout_noise: bool = True) -> str:
    """Remove scripts, styles, and optional layout noise from raw HTML."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(STRIP_TAGS):
        tag.decompose()

    if strip_layout_noise:
        for sel in NOISE_SELECTORS:
            for el in soup.select(sel):
                # Keep if it contains substantial content (e.g. > 500 chars)
                if len(el.get_text(strip=True)) < 500:
                    el.decompose()

    return str(soup)


def html_to_clean_markdown(html: str, strip_layout_noise: bool = True) -> str:
    """Convert raw HTML into compact, LLM-friendly Markdown."""
    cleaned = clean_html(html, strip_layout_noise=strip_layout_noise)
    converter = html2text.HTML2Text()
    converter.ignore_links = False
    converter.ignore_images = True
    converter.ignore_emphasis = False
    converter.body_width = 0
    converter.skip_internal_links = True
    md = converter.handle(cleaned)
    # Collapse excessive blank lines
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()
