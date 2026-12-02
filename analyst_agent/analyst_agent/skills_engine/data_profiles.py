"""Automatic dataset-shape profiling & language detection for user-friendly, domain-accurate skills."""
from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from analyst_agent.config.models import DatasetBufferSummary
from analyst_agent.skills_engine.telemetry import crash_profile

VIETNAMESE_DIACRITICS_RE = re.compile(
    r"[ăâđêôơưĂÂĐÊÔƠƯáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]"
)
DEFAULT_GENERIC_GOALS = {
    "analyze pricing distribution, detect data anomalies, benchmark competitors, and visualize key trends.",
    "run full 13-skill suite on scraped dataset",
    "comprehensive analysis",
}


def detect_language(goal: str, items: List[Dict[str, Any]]) -> str:
    """Return 'vi' when the user goal is Vietnamese or when using a generic default goal on Vietnamese data."""
    goal_clean = (goal or "").strip()
    if VIETNAMESE_DIACRITICS_RE.search(goal_clean):
        return "vi"
    if goal_clean.casefold() in DEFAULT_GENERIC_GOALS or not goal_clean:
        sample = " ".join(
            str(it.get("title") or it.get("name") or "") + " " + str(it.get("summary") or "")[:200]
            for it in items[:15]
        )
        if len(VIETNAMESE_DIACRITICS_RE.findall(sample)) >= 6:
            return "vi"
    return "en"


@dataclass
class LotteryDraw:
    item_index: int
    date: str
    title: str
    source_url: str
    db: str
    g1: str
    g2: str
    g3: List[str]
    g4: List[str]
    g5: str
    g6: List[str]
    g7: str
    g8: str
    concatenated_tiers: List[str] = field(default_factory=list)

    @property
    def all_numbers(self) -> List[str]:
        return [self.db, self.g1, self.g2] + self.g3 + self.g4 + [self.g5] + self.g6 + [self.g7, self.g8]

    @property
    def last2(self) -> List[str]:
        return [n[-2:] for n in self.all_numbers if len(n) >= 2]


@dataclass
class DatasetProfile:
    """High-level structural classification of a dataset so every skill produces relevant, clean output."""

    profile_type: str  # crash_telemetry | lottery_results | commerce_catalog | reviews_feedback | news_content | financial_metrics | general
    label_en: str
    label_vi: str
    language: str = "en"
    content_groups: Dict[str, int] = field(default_factory=dict)
    has_commercial_pricing: bool = False
    has_meaningful_sentiment: bool = False
    is_single_domain: bool = True
    goal_mismatch_warning: Optional[str] = None
    lottery_draws: List[LotteryDraw] = field(default_factory=list)
    lottery_meta: Dict[str, Any] = field(default_factory=dict)
    recommended_charts: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.label_vi if self.language == "vi" else self.label_en

    def as_dict(self) -> Dict[str, Any]:
        return {
            "profile_type": self.profile_type,
            "label": self.label,
            "language": self.language,
            "content_groups": self.content_groups,
            "has_commercial_pricing": self.has_commercial_pricing,
            "has_meaningful_sentiment": self.has_meaningful_sentiment,
            "is_single_domain": self.is_single_domain,
            "goal_mismatch_warning": self.goal_mismatch_warning,
            "notes": self.notes,
        }


def _parse_lottery_draws(items: List[Dict[str, Any]]) -> Tuple[List[LotteryDraw], Dict[str, int], Dict[str, Any]]:
    """Deterministically parse Vietnamese lottery draw records (e.g. xskt.vn XSMN/XSMT/XSMB)."""
    draws: List[LotteryDraw] = []
    groups: Counter[str] = Counter()
    archive_info: Optional[Dict[str, Any]] = None
    prize_info_item: Optional[Dict[str, Any]] = None

    for it in items:
        meta = it.get("_meta") or {}
        idx = int(meta.get("item_index") or 0)
        url = str(meta.get("source_url") or "")
        title = str(it.get("title") or "")
        summary = str(it.get("summary") or "")
        combined = f"{title} {summary}".casefold()

        if "đb:" in summary.casefold() and "giải 1:" in summary.casefold():
            groups["Kết quả quay thưởng"] += 1
            date_m = re.search(r"(\d{2}[-/]\d{2}[-/]\d{4})", title)
            date_str = date_m.group(1) if date_m else f"Kỳ #{idx}"

            def _grab(pattern: str) -> str:
                m = re.search(pattern, summary, flags=re.IGNORECASE)
                return m.group(1) if m else ""

            db = _grab(r"ĐB:\s*(\d+)")
            g1 = _grab(r"Giải\s*1:\s*(\d+)")
            g2 = _grab(r"Giải\s*2:\s*(\d+)")
            g3_raw = _grab(r"Giải\s*3:\s*([\d\s,-]+)")
            g4_raw = _grab(r"Giải\s*4:\s*([\d\s,-]+)")
            g5 = _grab(r"Giải\s*5:\s*(\d+)")
            g6_raw = _grab(r"Giải\s*6:\s*([\d\s,-]+)")
            g7 = _grab(r"Giải\s*7:\s*(\d+)")
            g8 = _grab(r"Giải\s*8:\s*(\d+)")

            concat_tiers: List[str] = []

            def _split_tier(raw: str, width: int, expected_count: int, tier_name: str) -> List[str]:
                tokens = [t for t in re.split(r"[\s,-]+", raw.strip()) if t]
                if len(tokens) == 1 and len(tokens[0]) == width * expected_count:
                    concat_tiers.append(tier_name)
                    s = tokens[0]
                    return [s[i : i + width] for i in range(0, len(s), width)]
                return tokens

            g3 = _split_tier(g3_raw, 5, 2, "Giải 3")
            g4 = _split_tier(g4_raw, 5, 7, "Giải 4")
            g6 = _split_tier(g6_raw, 4, 3, "Giải 6")

            draws.append(
                LotteryDraw(
                    item_index=idx,
                    date=date_str,
                    title=title,
                    source_url=url,
                    db=db,
                    g1=g1,
                    g2=g2,
                    g3=g3,
                    g4=g4,
                    g5=g5,
                    g6=g6,
                    g7=g7,
                    g8=g8,
                    concatenated_tiers=concat_tiers,
                )
            )
        elif "dự đoán" in combined:
            groups["Link dự đoán"] += 1
        elif "30 lần quay" in combined or "30 ngày" in combined or "lịch sử" in combined:
            groups["Lưu trữ lịch sử"] += 1
            archive_info = {"item_index": idx, "title": title, "summary": summary, "source_url": url}
        else:
            groups["Giới thiệu / Cơ cấu giải"] += 1
            if "cơ cấu giải" in combined or "quay thưởng" in combined:
                prize_info_item = {"item_index": idx, "title": title, "summary": summary, "source_url": url}

    all_last2 = [x for d in draws for x in d.last2]
    last2_counts = Counter(all_last2)
    dau_counts = {str(i): 0 for i in range(10)}
    duoi_counts = {str(i): 0 for i in range(10)}
    for pair in all_last2:
        if len(pair) == 2 and pair.isdigit():
            dau_counts[pair[0]] += 1
            duoi_counts[pair[1]] += 1

    reconciled_db = False
    if draws and archive_info and draws[0].db and draws[0].db in archive_info.get("summary", ""):
        reconciled_db = True

    def _quantiles(vals: List[int]) -> Optional[Dict[str, Any]]:
        if len(vals) < 2:
            return None
        q = statistics.quantiles(vals, n=4)
        return {
            "count": len(vals),
            "min": min(vals),
            "p25": round(q[0], 2),
            "median": round(q[1], 2),
            "mean": round(statistics.mean(vals), 2),
            "p75": round(q[2], 2),
            "max": max(vals),
        }

    g8_vals = [int(d.g8) for d in draws if d.g8.isdigit()]
    db2_vals = [int(d.db[-2:]) for d in draws if len(d.db) >= 2 and d.db[-2:].isdigit()]

    meta_info: Dict[str, Any] = {
        "draws_count": len(draws),
        "total_prizes_parsed": len(all_last2),
        "top_last2": last2_counts.most_common(10),
        "dau_counts": dau_counts,
        "duoi_counts": duoi_counts,
        "reconciled_with_archive": reconciled_db,
        "archive_item": archive_info,
        "prize_info_item": prize_info_item,
        "g8_stats": _quantiles(g8_vals),
        "db_last2_stats": _quantiles(db2_vals),
    }
    return draws, dict(groups), meta_info


def detect_dataset_profile(
    items: List[Dict[str, Any]],
    buffer_summary: DatasetBufferSummary,
    goal: str = "",
) -> DatasetProfile:
    """
    Classify the dataset into one of 7 structural profiles using 0-token deterministic heuristics.
    Never mutates items and never drops records.
    """
    lang = detect_language(goal, items)
    domains = list(buffer_summary.domains_distribution.keys())
    is_single_domain = len(domains) <= 1
    coverage = buffer_summary.field_coverage or {}
    numeric_fields = set(buffer_summary.numeric_stats.keys())
    non_neutral_sent = sum(
        1
        for it in items
        if str(it.get("_analysis", {}).get("sentiment") or "neutral").lower() in {"positive", "negative"}
    )
    has_sentiment = bool(items) and (non_neutral_sent / len(items) >= 0.2)

    # 1. Crash Telemetry (handled by dedicated crash_profile)
    if crash_profile(items) is not None:
        return DatasetProfile(
            profile_type="crash_telemetry",
            label_en="Application Crash Telemetry",
            label_vi="Dữ liệu Lỗi Ứng dụng (Crash Telemetry)",
            language=lang,
            has_commercial_pricing=False,
            has_meaningful_sentiment=False,
            is_single_domain=is_single_domain,
        )

    # 2. Lottery / Draw Results
    lottery_signals = sum(
        1
        for it in items
        if (
            "đb:" in str(it.get("summary") or "").casefold()
            or "xổ số" in str(it.get("title") or "").casefold()
            or "kqxs" in str(it.get("title") or "").casefold()
            or "xskt" in str((it.get("_meta") or {}).get("domain") or "").casefold()
        )
    )
    if items and lottery_signals >= max(2, int(len(items) * 0.3)):
        draws, groups, meta_info = _parse_lottery_draws(items)
        mismatch = None
        goal_low = (goal or "").casefold()
        if any(tok in goal_low for tok in ("pricing", "price", "competitor", "giá bán", "đối thủ")):
            mismatch = (
                "Mục tiêu phân tích đang nhắc tới giá bán/đối thủ, nhưng dữ liệu thực tế là kết quả xổ số (0% giá sản phẩm, 1 tên miền). "
                "Hệ thống đã tự động chuyển trọng tâm sang phân tích kỳ quay, tần suất số và chất lượng dữ liệu."
                if lang == "vi"
                else "The requested goal mentions pricing/competitors, but this dataset contains lottery results from a single domain (0% price coverage). "
                "Analysis has been adapted to draw schedules, prize-tier validation, and descriptive number frequencies."
            )
        return DatasetProfile(
            profile_type="lottery_results",
            label_en="Lottery Results & Draw Feed",
            label_vi="Kết quả Xổ số & Lịch quay thưởng",
            language=lang,
            content_groups=groups,
            has_commercial_pricing=False,
            has_meaningful_sentiment=False,
            is_single_domain=is_single_domain,
            goal_mismatch_warning=mismatch,
            lottery_draws=draws,
            lottery_meta=meta_info,
            recommended_charts=["content_groups", "dau_frequency", "top_last2", "field_coverage"],
            notes=[
                "Mẫu thống kê lô tô chỉ mang tính mô tả lịch sử, không dự đoán kết quả tương lai."
                if lang == "vi"
                else "Number frequencies are descriptive historical summaries only and do not predict future draws."
            ],
        )

    # 3. Reviews / Customer Feedback
    review_fields = {"review", "comment", "feedback", "review_text", "pros", "cons", "sentiment"}
    has_review_field = any(coverage.get(f, 0.0) > 20.0 for f in review_fields)
    if has_review_field:
        return DatasetProfile(
            profile_type="reviews_feedback",
            label_en="Customer Reviews & Feedback",
            label_vi="Đánh giá & Phản hồi Khách hàng",
            language=lang,
            has_commercial_pricing=coverage.get("price", 0.0) > 20.0,
            has_meaningful_sentiment=True,
            is_single_domain=is_single_domain,
            recommended_charts=["sentiment", "numeric_stats", "top_keywords", "field_coverage"],
        )

    # 4. E-Commerce / Product Catalog
    price_cov = max(coverage.get("price", 0.0), coverage.get("price_num", 0.0), coverage.get("cost", 0.0))
    rating_cov = max(coverage.get("rating", 0.0), coverage.get("rating_num", 0.0), coverage.get("stars", 0.0))
    commerce_fields = {"sku", "brand", "discount", "stock", "seller", "shop", "product_name"}
    has_commerce_meta = any(coverage.get(f, 0.0) > 20.0 for f in commerce_fields)
    if price_cov >= 25.0 or (rating_cov >= 25.0 and has_commerce_meta):
        return DatasetProfile(
            profile_type="commerce_catalog",
            label_en="E-Commerce & Product Catalog",
            label_vi="Danh mục Sản phẩm & Thương mại điện tử",
            language=lang,
            has_commercial_pricing=price_cov >= 25.0,
            has_meaningful_sentiment=has_sentiment,
            is_single_domain=is_single_domain,
            recommended_charts=["numeric_stats", "domain_breakdown", "top_keywords", "field_coverage"],
        )

    # 5. Financial / Quantitative Metrics Table
    metric_hints = {"revenue", "profit", "cost", "mrr", "arr", "volume", "close", "open", "views", "clicks", "conversions", "score", "amount"}
    has_metric_col = bool(numeric_fields & metric_hints) or (len(numeric_fields) >= 1 and coverage.get("summary", 0.0) < 20.0)
    if has_metric_col:
        return DatasetProfile(
            profile_type="financial_metrics",
            label_en="Quantitative Metrics & KPI Table",
            label_vi="Bảng Chỉ số & Số liệu Định lượng",
            language=lang,
            has_commercial_pricing="price" in numeric_fields,
            has_meaningful_sentiment=False,
            is_single_domain=is_single_domain,
            recommended_charts=["numeric_stats", "field_coverage"],
        )

    # 6. News / Articles / Directory Content Feed
    if coverage.get("title", 0.0) >= 50.0 and (coverage.get("summary", 0.0) >= 20.0 or coverage.get("link", 0.0) >= 50.0):
        mismatch = None
        goal_low = (goal or "").casefold()
        if any(tok in goal_low for tok in ("pricing", "price", "giá bán")) and price_cov == 0.0:
            mismatch = (
                "Dữ liệu thu thập là danh sách bài viết/nội dung (không có cột giá). Báo cáo tập trung vào chủ đề, độ đầy đủ và chất lượng trích xuất."
                if lang == "vi"
                else "This dataset is a content/article feed with 0% price coverage. Analysis focuses on topic clusters, completeness, and extraction quality."
            )
        return DatasetProfile(
            profile_type="news_content",
            label_en="Articles, News & Content Directory",
            label_vi="Tin tức, Bài viết & Danh mục Nội dung",
            language=lang,
            has_commercial_pricing=False,
            has_meaningful_sentiment=has_sentiment,
            is_single_domain=is_single_domain,
            goal_mismatch_warning=mismatch,
            recommended_charts=["field_coverage", "domain_breakdown", "top_keywords"],
        )

    # 7. General / Mixed Dataset
    return DatasetProfile(
        profile_type="general",
        label_en="General Structured Dataset",
        label_vi="Tập dữ liệu Có cấu trúc Tổng quát",
        language=lang,
        has_commercial_pricing=price_cov >= 25.0,
        has_meaningful_sentiment=has_sentiment,
        is_single_domain=is_single_domain,
        recommended_charts=["field_coverage", "numeric_stats", "top_keywords"],
    )
