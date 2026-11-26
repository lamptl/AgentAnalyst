from __future__ import annotations

from typing import Any, Dict, List


class DataQualityJudge:
    """Evaluates extracted records and page content for blocks, emptiness, or missing fields."""

    BLOCK_MARKERS = (
        "access denied",
        "403 forbidden",
        "please enable javascript",
        "enable cookies",
        "attention required! | cloudflare",
        "unusual traffic from your computer network",
    )

    @classmethod
    def evaluate_page(cls, html: str, items: List[Dict[str, Any]], url: str) -> List[str]:
        warnings: List[str] = []
        lower = html.lower()
        for marker in cls.BLOCK_MARKERS:
            if marker in lower and len(items) == 0:
                warnings.append(f"Possible bot-block detected on {url} ('{marker}')")
                break

        if not items:
            warnings.append(f"No structured items extracted from {url}")
            return warnings

        # Check null ratio
        total_cells = 0
        null_cells = 0
        for item in items:
            for val in item.values():
                total_cells += 1
                if val is None or val == "":
                    null_cells += 1
        if total_cells > 0 and (null_cells / total_cells) > 0.5:
            warnings.append(
                f"High missing-field ratio ({null_cells}/{total_cells} empty) on {url}"
            )
        return warnings
