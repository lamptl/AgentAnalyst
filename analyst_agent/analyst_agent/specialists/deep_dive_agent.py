from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine, Dict, List, Optional, Tuple

from analyst_agent.specialists.llm_client import AnalystLLMClient, fallback_reason

RescrapeCallback = Callable[[str], Coroutine[Any, Any, Optional[Dict[str, Any]]]]


class DeepDiveEnrichmentAgent:
    """
    STAGE 3B (Deep-Dive & Semantic Enrichment Specialist Sub-Agent):
    - Enriches items in batches with semantic tags (`_analysis`: `category`, `sentiment`, `keywords`, `quality_tier`).
    - When an item is sparse (missing core fields) and `enable_deep_rescrape` is enabled, uses `_meta.source_url`
      (or item detail URL) to call back into `scraper_agent` and fetch deep context.
    """

    def __init__(
        self,
        llm_client: Optional[AnalystLLMClient] = None,
        rescrape_callback: Optional[RescrapeCallback] = None,
        batch_size: int = 15,
    ) -> None:
        self._llm = llm_client
        self._rescrape_cb = rescrape_callback
        self._batch_size = batch_size
        self.warnings: List[str] = []

    async def enrich_items(
        self,
        items: List[Dict[str, Any]],
        goal: str,
        use_llm: bool = True,
        enable_deep_rescrape: bool = False,
    ) -> Tuple[List[Dict[str, Any]], int, float]:
        if not items:
            return items, 0, 0.0

        total_tokens = 0
        total_cost = 0.0

        # Optional deep re-scrape on sparse items using their detail link or _meta.source_url
        if enable_deep_rescrape and self._rescrape_cb is not None:
            for it in items[:5]:
                non_meta_vals = [v for k, v in it.items() if k != "_meta" and not k.endswith("_num") and v]
                if len(non_meta_vals) <= 1:
                    target_url = str(it.get("url") or it.get("link") or it["_meta"]["source_url"])
                    try:
                        deep_data = await self._rescrape_cb(target_url)
                        if deep_data:
                            previous = {k: deepcopy(v) for k, v in it.items() if k not in ("_meta", "_analysis")}
                            new_meta = deep_data.get("_meta") or {}
                            provenance = {
                                "source_url": str(new_meta.get("source_url") or target_url),
                                "retrieved_at": datetime.now(timezone.utc).isoformat(),
                                "previous_values": previous,
                                "previous_content_hash": it["_meta"].get("content_hash"),
                            }
                            # Drop derived values before replacing raw fields.
                            for key in list(it):
                                if key.endswith("_num") and key[:-4] in it:
                                    it.pop(key)
                            it.update({k: v for k, v in deep_data.items() if k not in ("_meta", "_analysis") and v is not None})
                            it["_meta"].setdefault("enrichment_history", []).append(provenance)
                            it["_meta"]["source_url"] = provenance["source_url"]
                            from urllib.parse import urlparse
                            it["_meta"]["domain"] = urlparse(provenance["source_url"]).netloc or "local"
                            it["_meta"]["deep_rescrape"] = True
                        else:
                            self.warnings.append(f"Deep rescrape returned no data for item {it['_meta']['item_index']}.")
                    except Exception as exc:
                        self.warnings.append(f"Deep rescrape failed for item {it['_meta']['item_index']} ({type(exc).__name__}).")

        # Deterministic baseline enrichment (0-token)
        for it in items:
            it.setdefault("_analysis", self._deterministic_tag(it))

        if not use_llm or self._llm is None:
            return items, 0, 0.0

        sys_prompt = (
            "You are the Stage 3B Semantic Enrichment Specialist Agent. "
            "For each item, assign a concise category, sentiment (positive|neutral|negative), "
            "and up to 3 keywords relevant to the analysis goal. Output valid JSON only."
        )

        for start in range(0, len(items), self._batch_size):
            batch = items[start : start + self._batch_size]
            payload = [
                {
                    "item_index": row["_meta"]["item_index"],
                    **{
                        k: (v[:200] if isinstance(v, str) else v)
                        for k, v in row.items()
                        if k not in ("_meta", "_analysis")
                    },
                }
                for row in batch
            ]
            user_prompt = (
                f"Analysis Goal: {goal}\n"
                f"Items Batch:\n{json.dumps(payload, ensure_ascii=False)}\n\n"
                "Return JSON object:\n"
                '{"enrichments": [{"item_index": 1, "category": "...", "sentiment": "positive|neutral|negative", "keywords": ["..."]}]}'
            )
            try:
                res = await self._llm.complete_json(sys_prompt, user_prompt)
                total_tokens += res.prompt_tokens + res.completion_tokens
                total_cost += res.cost_usd
                by_idx = {row["_meta"]["item_index"]: row for row in batch}
                for enr in res.data.get("enrichments") or []:
                    if not isinstance(enr, dict):
                        continue
                    idx = enr.get("item_index")
                    if isinstance(idx, int) and idx in by_idx:
                        by_idx[idx]["_analysis"] = {
                            "category": str(enr.get("category") or "general"),
                            "sentiment": str(enr.get("sentiment") or "neutral"),
                            "keywords": list(enr.get("keywords") or [])[:4],
                        }
            except Exception as exc:
                self.warnings.append(f"Enrichment batch {start // self._batch_size + 1} used deterministic fallback ({fallback_reason(exc)}).")
                continue

        return items, total_tokens, total_cost

    @staticmethod
    def _deterministic_tag(item: Dict[str, Any]) -> Dict[str, Any]:
        from analyst_agent.skills_engine.telemetry import crash_profile
        if crash_profile([item]):
            return {"category": str(item.get("category") or item.get("issue_type") or "crash"),
                    "sentiment": "not_applicable",
                    "keywords": [str(item.get(key)) for key in ("platform", "method", "issue_type") if item.get(key)]}
        text_blob = " ".join(
            str(v).lower()
            for k, v in item.items()
            if k not in ("_meta", "_analysis") and isinstance(v, str)
        )
        pos_words = ("best", "great", "fast", "excellent", "top", "good", "tốt", "nhanh", "ưu đãi", "cao cấp")
        neg_words = ("error", "fail", "slow", "bug", "expensive", "poor", "lỗi", "chậm", "đắt", "kém")

        sentiment = "neutral"
        if any(w in text_blob for w in pos_words):
            sentiment = "positive"
        elif any(w in text_blob for w in neg_words):
            sentiment = "negative"

        has_price = any("price" in k.lower() for k in item.keys() if k != "_meta")
        category = "commercial_listing" if has_price else "content_record"
        return {
            "category": category,
            "sentiment": sentiment,
            "keywords": [k for k in item.keys() if k not in ("_meta", "_analysis") and not k.endswith("_num")][:3],
        }
