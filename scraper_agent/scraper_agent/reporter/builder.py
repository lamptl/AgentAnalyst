from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from scraper_agent.config.models import (
    CrawlJobRequest,
    CrawlReport,
    JobStatus,
    PageCrawlRecord,
    TelemetryMetrics,
)
from scraper_agent.config.settings import Settings, get_settings
from scraper_agent.auth.redactor import SecretRedactor
from scraper_agent.reporter.exporters import (
    export_csv,
    export_html_report,
    export_json,
    export_markdown_report,
)


class ReportBuilder:
    """Aggregates crawl records, computes telemetry, and writes requested report formats."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()

    def build_and_export(
        self,
        job_id: str,
        request: CrawlJobRequest,
        status: JobStatus,
        started_at: datetime,
        completed_at: datetime,
        items: List[Dict[str, Any]],
        pages: List[PageCrawlRecord],
        resolved_schema: Optional[Dict[str, Any]] = None,
        learned_css_selectors: Optional[Dict[str, Any]] = None,
        effective_mode: Optional[str] = None,
        llm_model: Optional[str] = None,
        raw_items_extracted: Optional[int] = None,
        auth_events: Optional[List[str]] = None,
        warnings: Optional[List[str]] = None,
        errors: Optional[List[str]] = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_cost_usd: float = 0.0,
        redactor: Optional[SecretRedactor] = None,
        duplicates_dropped: Optional[int] = None,
        items_limit_dropped: int = 0,
    ) -> CrawlReport:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", job_id):
            raise ValueError("Invalid job_id.")
        redactor = redactor or SecretRedactor()
        items = redactor.redact_data(items)
        pages = [PageCrawlRecord.model_validate(redactor.redact_data(page.model_dump(mode="json"))) for page in pages]
        for item in items:
            if isinstance(item.get("_meta"), dict):
                excluded = {"_meta", "page_index"} if item["_meta"].get("extraction_method") == "markdown_only" else {"_meta"}
                payload = {k: v for k, v in item.items() if k not in excluded}
                item["_meta"]["content_hash"] = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]
        total_duration = (completed_at - started_at).total_seconds()
        pages_req = len(pages)
        pages_ok = sum(1 for p in pages if p.success)
        pages_fail = pages_req - pages_ok
        avg_dur = (sum(p.duration_s for p in pages) / pages_req) if pages_req else 0.0
        raw_count = raw_items_extracted if raw_items_extracted is not None else sum(p.items_count for p in pages)
        unique_count = len(items)
        dups_dropped = duplicates_dropped if duplicates_dropped is not None else max(0, raw_count - unique_count - items_limit_dropped)

        telemetry = TelemetryMetrics(
            total_duration_s=total_duration,
            avg_page_duration_s=avg_dur,
            pages_requested=pages_req,
            pages_succeeded=pages_ok,
            pages_failed=pages_fail,
            raw_items_extracted=raw_count,
            unique_items_extracted=unique_count,
            duplicates_dropped=dups_dropped,
            items_limit_dropped=items_limit_dropped,
            cache_hits=sum(1 for p in pages if p.cache_hit),
            deterministic_hits=sum(1 for p in pages if p.extraction_method == "deterministic"),
            llm_calls=sum(1 for p in pages if p.extraction_method in ("llm", "llm_vision")),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            total_cost_usd=total_cost_usd,
        )

        job_dir = self._settings.output_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        exported: Dict[str, str] = {}
        if "json" in request.export_formats:
            exported["json"] = str(job_dir / "data.json")
        if "csv" in request.export_formats:
            exported["csv"] = str(job_dir / "data.csv")
        if "markdown" in request.export_formats:
            exported["markdown"] = str(job_dir / "report.md")
        if "html" in request.export_formats:
            exported["html"] = str(job_dir / "report.html")

        report = CrawlReport(
            job_id=job_id,
            status=status,
            effective_mode=effective_mode or request.extraction.mode.value,
            llm_model=llm_model,
            started_at=started_at,
            completed_at=completed_at,
            seed_urls=[redactor.redact(str(u)) for u in request.urls],
            extraction_prompt=redactor.redact(request.extraction.prompt),
            resolved_schema=redactor.redact_data(resolved_schema),
            learned_css_selectors=redactor.redact_data(learned_css_selectors),
            items=items,
            pages=pages,
            telemetry=telemetry,
            auth_events=redactor.redact_data(auth_events or []),
            warnings=list(dict.fromkeys(redactor.redact_data(warnings or []))),
            errors=redactor.redact_data(errors or []),
            output_dir=str(job_dir),
            exported_files=exported,
        )

        if "csv" in request.export_formats:
            export_csv(report.items, job_dir / "data.csv")
        if "markdown" in request.export_formats:
            export_markdown_report(report, job_dir / "report.md")
        if "html" in request.export_formats:
            export_html_report(report, job_dir / "report.html")
        if "json" in request.export_formats:
            export_json(report, job_dir / "data.json")

        return report
