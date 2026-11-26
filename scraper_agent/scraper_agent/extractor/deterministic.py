from __future__ import annotations

from typing import Any, Dict, List

from bs4 import BeautifulSoup


class DeterministicExtractor:
    """Runs learned CSS selector specifications against HTML without LLM cost."""

    @staticmethod
    def extract(html: str, spec: Dict[str, Any]) -> List[Dict[str, Any]]:
        base_selector = spec.get("base_selector")
        fields = spec.get("fields", [])
        if not base_selector or not fields:
            return []

        soup = BeautifulSoup(html, "lxml")
        containers = soup.select(base_selector)
        if not containers:
            return []

        items: List[Dict[str, Any]] = []
        for container in containers:
            row: Dict[str, Any] = {}
            non_empty = 0
            for field in fields:
                name = field.get("name")
                selector = field.get("selector")
                attr = field.get("attribute", "text")
                if not name:
                    continue
                target = container.select_one(selector) if selector else container
                if target is None:
                    row[name] = None
                    continue
                if attr == "text":
                    val = target.get_text(" ", strip=True)
                else:
                    val = target.get(attr)
                    if isinstance(val, list):
                        val = " ".join(val)
                row[name] = val or None
                if row[name] is not None:
                    non_empty += 1
            if non_empty > 0:
                items.append(row)

        return items
