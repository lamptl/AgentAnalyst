"""Wait for rendered application data rather than treating network-idle as data readiness."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlsplit

from playwright.async_api import Error, Page


@dataclass
class RenderedContent:
    state: str
    text: str
    rows: int
    issue_links: int


def is_crashlytics_list(url: str) -> bool:
    parsed = urlsplit(url)
    return (parsed.hostname == 'console.firebase.google.com'
            and '/crashlytics/' in parsed.path and parsed.path.rstrip('/').endswith('/issues'))


SNAPSHOT_JS = r"""() => {
    const roots = [document];
    const visible = el => {
        const rect = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        return rect.width > 0 && rect.height > 0 && style.display !== 'none'
            && style.visibility !== 'hidden' && style.opacity !== '0' && !el.closest('[hidden],[aria-hidden="true"]');
    };
    for (let i = 0; i < roots.length; i++) {
        for (const el of roots[i].querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);
    }
    const all = selector => roots.flatMap(root => Array.from(root.querySelectorAll(selector)));
    const rows = all('tbody tr, [role="row"]').filter(el => visible(el)
        && el.querySelector('td,[role="cell"],[role="gridcell"]') && (el.innerText || el.textContent || '').trim()).length;
    const issueAnchors = all('a[href]').filter(el => {
        try { const u = new URL(el.getAttribute('href'), location.href);
            return visible(el) && u.origin === location.origin && /\/crashlytics\/.*\/issues\/[^/]+/.test(u.pathname);
        } catch { return false; }
    });
    const parts = [];
    function walk(node) {
        if (node.nodeType === Node.TEXT_NODE) {
            const text = (node.textContent || '').trim();
            if (text && node.parentElement && visible(node.parentElement)) parts.push(text);
            return;
        }
        if (node.nodeType === Node.ELEMENT_NODE) {
            if (!visible(node) || node.matches('script,style,template,noscript,svg,nav,header,footer,aside,[role="navigation"],[role="banner"]')) return;
        }
        for (const child of node.childNodes) walk(child);
        if (node.shadowRoot) walk(node.shadowRoot);
    }
    walk(document.body);
    const links = issueAnchors.slice(0, 200).map(el => `${(el.innerText || el.textContent || '').trim()}: ${el.href}`);
    const text = parts.join('\n') + (links.length ? '\nIssue links:\n' + links.join('\n') : '');
    const busy = all('[aria-busy="true"],[role="progressbar"],mat-spinner,mat-progress-spinner').some(visible);
    const auth = all('input[type="password"],input[name="identifier"],input[type="email"]').some(visible)
        || text.toLowerCase().includes('the project does not exist or you do not have permission to list apps in the project');
    const empty = /\bno (?:issues(?: found| to (?:display|show))?|crashes(?: found)?|data available)\b|không có (?:sự cố|dữ liệu)/i.test(text);
    const state = auth ? 'auth' : busy ? 'loading' : rows || issueAnchors.length ? 'ready' : empty ? 'empty' : 'loading';
    return {state, text: text.slice(0, 120000), rows, issue_links: issueAnchors.length};
}"""


async def wait_for_crashlytics_content(page: Page, timeout_ms: int, check_navigation: Callable[[], None]) -> Optional[RenderedContent]:
    """A Firebase header/account avatar alone is not an issues dataset."""
    if not is_crashlytics_list(page.url):
        return None
    deadline = time.monotonic() + timeout_ms / 1000
    stable = None
    stable_since = 0.0
    while time.monotonic() < deadline:
        check_navigation()
        if not is_crashlytics_list(page.url):
            return None  # An SSO redirect is handled by the navigation/auth guards.
        try:
            snapshot = await page.evaluate(SNAPSHOT_JS)
        except Error:
            if page.is_closed():
                raise
            stable = None
            await asyncio.sleep(0.25)
            continue
        result = RenderedContent(**snapshot)
        if result.state == 'auth':
            return result
        if result.state in {'ready', 'empty'}:
            signature = (result.state, result.text, result.rows, result.issue_links)
            if signature != stable:
                stable, stable_since = signature, time.monotonic()
            elif time.monotonic() - stable_since >= 0.5:
                return result
        else:
            stable = None
        await asyncio.sleep(0.25)
    raise TimeoutError(
        'Firebase Crashlytics is still loading: no rendered issue rows or explicit empty state appeared '
        f'within {timeout_ms / 1000:g}s. The page shell was not sent for extraction. '
        'Check that the issues table loads in the browser, or increase params.page_timeout_ms.'
    )
