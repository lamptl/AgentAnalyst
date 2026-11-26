from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from scraper_agent.config.models import (
    CrawlJobRequest,
    CrawlReport,
    ExtractionConfig,
    JobStatus,
    PaginationConfig,
    PaginationMode,
)


def test_pagination_validation():
    cfg = PaginationConfig(mode=PaginationMode.URL_PATTERN, start_page=2, end_page=5, url_pattern="https://example.com/?page={page}")
    assert cfg.start_page == 2
    assert cfg.end_page == 5

    with pytest.raises(ValidationError):
        PaginationConfig(mode=PaginationMode.URL_PATTERN, start_page=5, end_page=2)

    with pytest.raises(ValidationError):
        PaginationConfig(page_numbers=[0, 1])


def test_crawl_job_request_defaults():
    req = CrawlJobRequest(
        urls=["https://example.com"],
        extraction=ExtractionConfig(prompt="Extract titles"),
    )
    assert req.params.max_pages == 10
    assert req.params.total_timeout_s == 600
    assert "json" in req.export_formats


def test_crawl_report_mandatory_item_meta():
    now = datetime.now(timezone.utc)
    report = CrawlReport(
        job_id="job_test_meta",
        status=JobStatus.COMPLETED,
        effective_mode="llm",
        started_at=now,
        completed_at=now,
        seed_urls=["https://example.com/catalog"],
        extraction_prompt="Extract items",
        items=[{"name": "Product A", "price": "$15"}],
    )
    assert "_meta" in report.items[0]
    meta = report.items[0]["_meta"]
    assert meta["item_index"] == 1
    assert meta["page_index"] == 1
    assert meta["source_url"] == "https://example.com/catalog"
    assert meta["seed_url"] == "https://example.com/catalog"
    assert meta["domain"] == "example.com"
    assert meta["extraction_method"] == "llm"
    assert len(meta["content_hash"]) == 16
