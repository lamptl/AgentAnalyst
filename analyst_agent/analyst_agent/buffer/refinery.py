from __future__ import annotations

import csv
import hashlib
import json
import io
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from analyst_agent.config.models import DatasetBufferSummary, FieldNumericStats


class RefineryBufferAgent:
    """
    STAGE 1 (Outer Loop Buffer & Mechanical CLI):
    - Loads one or more scraper_agent outputs (`data.json` or job directories).
    - Guarantees mandatory `_meta` (`item_index`, `source_url`, `domain`, `content_hash`) on every record.
    - Deduplicates across jobs using `_meta.content_hash`.
    - Parses numeric/price/metric strings into `<field>_num` floats (0 tokens).
    - Computes exact quantitative statistics, field coverage, domain distribution, and keyword frequencies.
    """

    _NUMERIC_KEY_HINTS = (
        "price",
        "cost",
        "amount",
        "salary",
        "fee",
        "rate",
        "rating",
        "score",
        "stars",
        "review",
        "views",
        "count",
        "total",
        "discount",
        "qty",
        "quantity",
    )

    _STOPWORDS = {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "you", "your", "our", "all", "can",
        "will", "more", "about", "into", "than", "other", "new", "https", "http",
        "www", "com", "html", "của", "và", "các", "có", "cho", "trong", "được",
        "với", "những", "một", "là", "này", "để", "khi", "theo", "tại", "từ",
    }

    @staticmethod
    def _clean_str(val: Any) -> Any:
        if isinstance(val, str):
            cleaned = re.sub(r"\s+", " ", val).strip()
            return cleaned if cleaned else None
        return val

    @staticmethod
    def parse_number(val: Any, locale: Optional[str] = None) -> Optional[float]:
        """Parse one metric without joining separate numbers (notably rating / scale).

        Mixed separators use the rightmost separator as decimal. A single group
        of three digits is treated as thousands unless a locale is supplied.
        """
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val) if math.isfinite(val) else None
        if not isinstance(val, str) or not val.strip() or len(val) > 80:
            return None
        raw = val.strip().replace("−", "-")
        rating = re.fullmatch(r"([+-]?\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)", raw)
        if rating:
            numerator, denominator = (float(x.replace(",", ".")) for x in rating.groups())
            return numerator if denominator > 0 and 0 <= numerator <= denominator else None
        match = re.fullmatch(
            r"[^\d+\-]*([+-]?\d+(?:[.,]\d+|[ \u00a0\u202f]\d{3})*)\s*([kKmMbB])?([^\d]*)", raw
        )
        if not match:
            return None
        number, suffix, tail = match.groups()
        if any(c in tail for c in "/–—-") and tail.strip().lower() not in {"/month", "/year", "/mo", "/yr"}:
            return None
        number = re.sub(r"[ \u00a0\u202f]", "", number)
        if "." in number and "," in number:
            decimal = "." if number.rfind(".") > number.rfind(",") else ","
            thousands = "," if decimal == "." else "."
            # Reject malformed grouping instead of guessing a partial value.
            integer, fraction = number.rsplit(decimal, 1)
            if not re.fullmatch(r"[+-]?\d{1,3}(?:" + re.escape(thousands) + r"\d{3})+", integer):
                return None
            number = integer.replace(thousands, "") + "." + fraction
        elif "." in number or "," in number:
            sep = "." if "." in number else ","
            decimal = "," if locale in {"vi", "vi_VN", "de", "de_DE"} else "." if locale in {"en", "en_US"} else None
            grouped = re.fullmatch(r"[+-]?\d{1,3}(?:" + re.escape(sep) + r"\d{3})+", number)
            if sep != decimal and grouped and not suffix:
                number = number.replace(sep, "")
            elif number.count(sep) == 1:
                number = number.replace(sep, ".")
            else:
                return None
        try:
            result = float(number) * ({"k": 1e3, "m": 1e6, "b": 1e9}.get((suffix or "").lower(), 1))
            return result if math.isfinite(result) else None
        except ValueError:
            return None

    @staticmethod
    def _compute_content_hash(item: Dict[str, Any]) -> str:
        payload = {
            k: v
            for k, v in item.items()
            if k not in ("_meta", "_analysis") and not (k.endswith("_num") and k[:-4] in item)
        }
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _percentile(sorted_vals: List[float], q: float) -> float:
        if not sorted_vals:
            return 0.0
        idx = (len(sorted_vals) - 1) * q
        lower = int(idx)
        upper = min(lower + 1, len(sorted_vals) - 1)
        weight = idx - lower
        return round(sorted_vals[lower] * (1 - weight) + sorted_vals[upper] * weight, 2)

    def load_sources(self, data_sources: List[str]) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
        """
        Load items from:
        1. scraper_agent job folders or `data.json` files
        2. External `.json`, `.jsonl`, `.csv`, or `.md`/`.txt` files selected via browser/file picker.
        """
        self.ingestion_warnings: List[str] = []
        self.rejected_records_count = 0
        raw_items: List[Dict[str, Any]] = []
        resolved_files: List[str] = []
        job_ids: List[str] = []

        for src in data_sources:
            p = Path(src).expanduser()
            if p.is_dir():
                candidate = p / "data.json"
                if candidate.exists():
                    p = candidate
            if not p.exists():
                raise FileNotFoundError(f"Data source not found: {src}")

            resolved_files.append(str(p.resolve()))
            suffix = p.suffix.lower()
            raw_text = p.read_text(encoding="utf-8-sig", errors="ignore")

            jid = p.parent.name if p.name == "data.json" else p.stem
            fallback_url = f"file://{p.name}"
            effective_mode = "external_file"
            items_list: List[Dict[str, Any]] = []

            if suffix == ".csv":
                reader = csv.DictReader(io.StringIO(raw_text))
                for row in reader:
                    if not row:
                        continue
                    parsed_row: Dict[str, Any] = dict(row)
                    if "_meta" in parsed_row and isinstance(parsed_row["_meta"], str):
                        try:
                            parsed_row["_meta"] = json.loads(parsed_row["_meta"])
                        except Exception:
                            parsed_row.pop("_meta", None)
                    items_list.append(parsed_row)
            elif suffix == ".jsonl":
                for line_number, line in enumerate(raw_text.splitlines(), start=1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if not isinstance(obj, dict):
                            raise ValueError("record must be a JSON object")
                        items_list.append(obj)
                    except (ValueError, TypeError) as exc:
                        self.rejected_records_count += 1
                        self.ingestion_warnings.append(f"{p.name}: line {line_number} rejected ({type(exc).__name__}).")
            elif suffix in (".md", ".txt"):
                items_list.append(
                    {
                        "title": p.stem,
                        "url": fallback_url,
                        "markdown": raw_text,
                    }
                )
                effective_mode = "markdown_only"
            else:
                payload = json.loads(raw_text)
                if isinstance(payload, dict):
                    jid = str(payload.get("job_id") or jid)
                    seed_urls = payload.get("seed_urls") or []
                    fallback_url = seed_urls[0] if seed_urls else fallback_url
                    effective_mode = str(payload.get("effective_mode") or "external_file")
                    items_list = payload.get("items") if isinstance(payload.get("items"), list) else [payload]
                elif isinstance(payload, list):
                    effective_mode = "external_file"
                    items_list = [x for x in payload if isinstance(x, dict)]

            if jid not in job_ids:
                job_ids.append(jid)

            for idx, item in enumerate(items_list, start=1):
                if not isinstance(item, dict):
                    continue
                item_copy = dict(item)
                meta = item_copy.get("_meta")
                if not isinstance(meta, dict):
                    src_url = str(
                        item_copy.get("source_url")
                        or item_copy.get("url")
                        or item_copy.get("link")
                        or fallback_url
                    )
                    meta = {
                        "item_index": idx,
                        "page_index": int(item_copy.get("page_index") or 1),
                        "source_url": src_url,
                        "seed_url": fallback_url,
                        "domain": urlparse(src_url).netloc or "local",
                        "source_title": item_copy.get("title") if effective_mode == "markdown_only" else None,
                        "extraction_method": effective_mode,
                        "content_hash": self._compute_content_hash(item_copy),
                    }
                else:
                    meta = dict(meta)
                    src_url = str(meta.get("source_url") or item_copy.get("url") or fallback_url)
                    meta["source_url"] = src_url
                    meta.setdefault("seed_url", fallback_url)
                    meta.setdefault("domain", urlparse(src_url).netloc or "local")
                    meta.setdefault("page_index", int(item_copy.get("page_index") or 1))
                    meta.setdefault("extraction_method", effective_mode)
                    meta.setdefault("content_hash", self._compute_content_hash(item_copy))

                item_copy["_meta"] = meta
                raw_items.append(item_copy)

        return raw_items, resolved_files, job_ids

    def refine_and_summarize(
        self,
        data_sources: List[str],
    ) -> Tuple[List[Dict[str, Any]], DatasetBufferSummary]:
        """Run full 0-token mechanical cleaning, deduplication, numeric parsing, and statistical profiling."""
        raw_items, resolved_files, job_ids = self.load_sources(data_sources)
        return self.refine_items(raw_items, resolved_files, job_ids)

    def refine_items(
        self,
        raw_items: List[Dict[str, Any]],
        resolved_files: Optional[List[str]] = None,
        job_ids: Optional[List[str]] = None,
        previous_summary: Optional[DatasetBufferSummary] = None,
    ) -> Tuple[List[Dict[str, Any]], DatasetBufferSummary]:
        """Re-profile the in-memory buffer after enrichment, including derived fields."""
        seen_hashes: set[str] = set()
        unique_items: List[Dict[str, Any]] = []
        dups_removed = 0

        domains_counter: Counter[str] = Counter()
        methods_counter: Counter[str] = Counter()
        url_index: Dict[str, List[int]] = {}
        field_non_null_counts: Counter[str] = Counter()
        numeric_buckets: Dict[str, List[float]] = {}
        word_counter: Counter[str] = Counter()

        for raw in raw_items:
            meta = dict(raw.get("_meta") or {})
            cleaned_row: Dict[str, Any] = {}
            for k, v in raw.items():
                if k == "_meta":
                    continue
                if k.endswith("_num") and k[:-4] in raw:
                    continue
                cleaned_row[k] = self._clean_str(v)

            if not any(v is not None for v in cleaned_row.values()):
                continue

            c_hash = self._compute_content_hash(cleaned_row)
            if meta.get("content_hash") and meta["content_hash"] != c_hash:
                meta.setdefault("source_content_hash", meta["content_hash"])
            if c_hash in seen_hashes:
                dups_removed += 1
                continue
            seen_hashes.add(c_hash)

            # Re-index globally 1..N across the merged buffer
            global_idx = len(unique_items) + 1
            meta["item_index"] = global_idx
            meta["content_hash"] = c_hash
            src_url = str(meta.get("source_url") or "unknown://source")
            domain = str(meta.get("domain") or urlparse(src_url).netloc or "local")
            meta["domain"] = domain
            method = str(meta.get("extraction_method") or "unknown")

            domains_counter[domain] += 1
            methods_counter[method] += 1
            url_index.setdefault(src_url, []).append(global_idx)

            # Parse numeric fields & gather text tokens
            for k, v in list(cleaned_row.items()):
                if k == "_analysis":
                    continue
                field_non_null_counts.setdefault(k, 0)
                if v is not None and v != "":
                    field_non_null_counts[k] += 1

                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    if not math.isfinite(v):
                        raise ValueError(f"Non-finite value in field {k!r}.")
                    numeric_buckets.setdefault(k, []).append(float(v))
                elif isinstance(v, str):
                    key_lower = k.lower()
                    if any(h in key_lower for h in self._NUMERIC_KEY_HINTS):
                        parsed_num = self.parse_number(v)
                        if parsed_num is not None:
                            num_key = f"{k}_num"
                            cleaned_row[num_key] = parsed_num
                            field_non_null_counts[num_key] += 1
                            numeric_buckets.setdefault(num_key, []).append(parsed_num)

                    # Extract keywords from text fields (excluding URLs)
                    if not v.startswith(("http://", "https://", "/")):
                        for tok in re.findall(r"[a-zA-ZÀ-ỹ]{3,20}", v.lower()):
                            if tok not in self._STOPWORDS:
                                word_counter[tok] += 1

            cleaned_row["_meta"] = meta
            unique_items.append(cleaned_row)

        total_unique = len(unique_items)
        if not total_unique:
            detail = " ".join(getattr(self, "ingestion_warnings", [])[:3])
            raise ValueError(f"No usable records found. {detail}".strip())
        field_coverage = {
            k: round((cnt / total_unique) * 100.0, 1)
            for k, cnt in field_non_null_counts.items()
        } if total_unique else {}

        numeric_stats: Dict[str, FieldNumericStats] = {}
        for k, vals in numeric_buckets.items():
            if not vals:
                continue
            s_vals = sorted(vals)
            n = len(s_vals)
            numeric_stats[k] = FieldNumericStats(
                field_name=k,
                count=n,
                min=round(s_vals[0], 2),
                max=round(s_vals[-1], 2),
                mean=round(sum(s_vals) / n, 2),
                median=self._percentile(s_vals, 0.5),
                p25=self._percentile(s_vals, 0.25),
                p75=self._percentile(s_vals, 0.75),
            )

        top_keywords = [
            {"keyword": w, "count": c}
            for w, c in word_counter.most_common(20)
        ]

        summary = DatasetBufferSummary(
            source_files=resolved_files or [],
            source_job_ids=job_ids or [],
            raw_items_count=previous_summary.raw_items_count if previous_summary else len(raw_items),
            unique_items_count=total_unique,
            duplicates_removed=dups_removed + (previous_summary.duplicates_removed if previous_summary else 0),
            rejected_records_count=getattr(self, "rejected_records_count", 0),
            ingestion_warnings=getattr(self, "ingestion_warnings", []),
            domains_distribution=dict(domains_counter),
            extraction_methods_distribution=dict(methods_counter),
            field_coverage=field_coverage,
            numeric_stats=numeric_stats,
            top_keywords=top_keywords,
            url_index=url_index,
        )
        return unique_items, summary
