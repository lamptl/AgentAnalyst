from __future__ import annotations

from typing import Any, Dict, List

from playwright.async_api import Page


async def extract_interactive_elements(page: Page, limit: int = 80) -> List[Dict[str, Any]]:
    """Return a compact list of visible interactive elements (links, buttons, inputs)."""
    js = """
    (limit) => {
        const els = Array.from(document.querySelectorAll('a, button, input, select, [role="button"]'));
        const out = [];
        for (const el of els) {
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) continue;
            const style = window.getComputedStyle(el);
            if (style.visibility === 'hidden' || style.display === 'none') continue;
            out.push({
                tag: el.tagName.toLowerCase(),
                text: (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().slice(0, 80),
                href: el.getAttribute('href') || '',
                id: el.id || '',
                classes: (typeof el.className === 'string' ? el.className : '').trim().slice(0, 80),
                rel: el.getAttribute('rel') || '',
                aria_label: el.getAttribute('aria-label') || '',
            });
            if (out.length >= limit) break;
        }
        return out;
    }
    """
    return await page.evaluate(js, limit)


async def get_pagination_candidates(page: Page) -> List[Dict[str, str]]:
    """Heuristic scan for 'Next' buttons or pagination links on the current page."""
    js = """
    () => {
        const keywords = ['next', 'tiếp', 'sau', 'load more', 'show more', '›', '»', '→'];
        const els = Array.from(document.querySelectorAll('a, button'));
        const candidates = [];
        for (const el of els) {
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) continue;
            const text = (el.innerText || el.getAttribute('aria-label') || '').trim();
            const rel = (el.getAttribute('rel') || '').toLowerCase();
            const lower = text.toLowerCase();
            if (rel === 'next' || keywords.some(k => lower.includes(k))) {
                let selector = el.tagName.toLowerCase();
                if (el.id) selector += '#' + CSS.escape(el.id);
                else if (rel === 'next') selector += '[rel="next"]';
                else if (el.className && typeof el.className === 'string') {
                    const firstCls = el.className.trim().split(/\\s+/)[0];
                    if (firstCls) selector += '.' + CSS.escape(firstCls);
                }
                candidates.push({
                    text: text.slice(0, 60),
                    href: el.getAttribute('href') || '',
                    selector: selector,
                    rel: rel,
                });
            }
        }
        return candidates.slice(0, 15);
    }
    """
    return await page.evaluate(js)


async def extract_same_domain_links(page: Page, limit: int = 30) -> List[str]:
    """Extract unique HTTP(S) links on the same host as the current page for max_depth crawling."""
    js = """
    (limit) => {
        const host = window.location.hostname;
        const seen = new Set();
        const out = [];
        for (const a of document.querySelectorAll('a[href]')) {
            try {
                const u = new URL(a.getAttribute('href'), window.location.href);
                if ((u.protocol === 'http:' || u.protocol === 'https:') && u.hostname === host) {
                    u.hash = '';
                    const clean = u.toString();
                    if (!seen.has(clean)) {
                        seen.add(clean);
                        out.push(clean);
                        if (out.length >= limit) break;
                    }
                }
            } catch (_) {}
        }
        return out;
    }
    """
    return await page.evaluate(js, limit)
