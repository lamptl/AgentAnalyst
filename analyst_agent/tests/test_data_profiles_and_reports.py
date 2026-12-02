"""Tests for automatic data-shape profiling, domain-relevant skills, and clean HTML/Markdown publishing."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.buffer.refinery import RefineryBufferAgent
from analyst_agent.config.models import AnalysisMode, AnalysisRequest
from analyst_agent.config.settings import AnalystSettings
from analyst_agent.reporter.publisher import ReportPublisher
from analyst_agent.skills_engine.data_profiles import detect_dataset_profile, detect_language
from analyst_agent.skills_engine.registry import BUILTIN_SKILLS


@pytest.fixture
def settings(tmp_path):
    return AnalystSettings(_env_file=None, data_dir=tmp_path / "state", output_dir=tmp_path / "out")


async def _run_analysis(rows, settings, tmp_path, **kwargs):
    src = tmp_path / "input.json"
    src.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return await DataAnalystAgent(settings=settings).run(
        AnalysisRequest(data_sources=[str(src)], mode=AnalysisMode.DETERMINISTIC_ONLY, **kwargs)
    )


def test_detect_profiles_across_six_data_shapes(tmp_path):
    refinery = RefineryBufferAgent()

    def _profile(rows, goal=""):
        src = tmp_path / f"sample_{abs(hash(json.dumps(rows, sort_keys=True)))}.json"
        src.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        items, summary = refinery.refine_and_summarize([str(src)])
        return detect_dataset_profile(items, summary, goal)

    # 1. Lottery results
    lottery = _profile(
        [
            {
                "title": "XSBTRE - Xổ số Bến Tre 24-11-2026",
                "price": None,
                "rating": None,
                "summary": "ĐB: 930332; Giải 1: 09501; Giải 2: 65318; Giải 3: 1471277664; Giải 4: 35425922974572792673393891846834870; Giải 5: 9899; Giải 6: 650260047914; Giải 7: 753; Giải 8: 61.",
                "link": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/",
                "_meta": {"source_url": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre", "domain": "xskt.vn"},
            },
            {
                "title": "XSBT - KQXS Bến Tre 17-11-2026",
                "price": None,
                "rating": None,
                "summary": "ĐB: 757539; Giải 1: 66390; Giải 2: 03965; Giải 3: 6070016709; Giải 4: 09802361937531110250433032622299462; Giải 5: 0530; Giải 6: 476377027283; Giải 7: 397; Giải 8: 02.",
                "link": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/",
                "_meta": {"source_url": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre", "domain": "xskt.vn"},
            },
        ],
        goal="Analyze pricing distribution, detect data anomalies, benchmark competitors, and visualize key trends.",
    )
    assert lottery.profile_type == "lottery_results"
    assert lottery.language == "vi"
    assert lottery.goal_mismatch_warning is not None
    assert len(lottery.lottery_draws) == 2
    assert len(lottery.lottery_draws[0].all_numbers) == 18
    assert lottery.lottery_draws[0].g3 == ["14712", "77664"]

    # 2. E-Commerce catalog
    commerce = _profile(
        [
            {"title": "Laptop A", "price": "$999", "rating": "4.7", "brand": "Acme", "_meta": {"source_url": "https://shop1.example/a"}},
            {"title": "Laptop B", "price": "$1299", "rating": "4.5", "brand": "Beta", "_meta": {"source_url": "https://shop2.example/b"}},
        ],
        goal="Compare laptop prices",
    )
    assert commerce.profile_type == "commerce_catalog"
    assert commerce.has_commercial_pricing is True
    assert commerce.language == "en"

    # 3. Reviews / feedback
    reviews = _profile(
        [
            {"title": "Great product", "review_text": "Loved the battery life", "rating": 5, "_meta": {"source_url": "https://rev.example/1"}},
            {"title": "Poor shipping", "review_text": "Arrived late", "rating": 2, "_meta": {"source_url": "https://rev.example/2"}},
        ]
    )
    assert reviews.profile_type == "reviews_feedback"
    assert reviews.has_meaningful_sentiment is True

    # 4. News / content directory
    news = _profile(
        [
            {"title": "AI Policy Update 2026", "summary": "New guidelines released today.", "link": "https://news.example/1", "_meta": {"source_url": "https://news.example/1"}},
            {"title": "Cloud Spending Trends", "summary": "Enterprises optimize GPU usage.", "link": "https://news.example/2", "_meta": {"source_url": "https://news.example/2"}},
        ]
    )
    assert news.profile_type == "news_content"
    assert news.has_commercial_pricing is False

    # 5. Financial / quantitative metrics
    metrics = _profile(
        [
            {"name": "Q1", "revenue": 120000, "profit": 32000, "_meta": {"source_url": "https://kpi.example/q1"}},
            {"name": "Q2", "revenue": 150000, "profit": 41000, "_meta": {"source_url": "https://kpi.example/q2"}},
        ]
    )
    assert metrics.profile_type == "financial_metrics"
    assert metrics.has_meaningful_sentiment is False


@pytest.mark.asyncio
async def test_lottery_dataset_produces_clean_vietnamese_skills_and_html(settings, tmp_path):
    rows = [
        {
            "title": "XSBTRE - Xổ số Bến Tre 24-11-2026",
            "price": None,
            "rating": None,
            "summary": "ĐB: 930332; Giải 1: 09501; Giải 2: 65318; Giải 3: 1471277664; Giải 4: 35425922974572792673393891846834870; Giải 5: 9899; Giải 6: 650260047914; Giải 7: 753; Giải 8: 61.",
            "link": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/",
            "_meta": {"source_url": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre", "domain": "xskt.vn"},
        },
        {
            "title": "XSBT - KQXS Bến Tre 17-11-2026",
            "price": None,
            "rating": None,
            "summary": "ĐB: 757539; Giải 1: 66390; Giải 2: 03965; Giải 3: 6070016709; Giải 4: 09802361937531110250433032622299462; Giải 5: 0530; Giải 6: 476377027283; Giải 7: 397; Giải 8: 02.",
            "link": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre/",
            "_meta": {"source_url": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre", "domain": "xskt.vn"},
        },
        {
            "title": "Dự đoán Xổ Số Miền Nam 01/12/2026",
            "price": None,
            "rating": None,
            "summary": None,
            "link": "https://xskt.vn/du-doan-ket-qua-xo-so-mien-nam-xsmn-c226/",
            "_meta": {"source_url": "https://xskt.vn/xsbt-ket-qua-xo-so-ben-tre", "domain": "xskt.vn"},
        },
    ]
    report = await _run_analysis(
        rows,
        settings,
        tmp_path,
        skills=[s.skill_id for s in BUILTIN_SKILLS],
        goal="Phân tích kết quả xổ số Bến Tre thân thiện người dùng",
    )

    # Chart power must NOT include fake sentiment chart; MUST include lottery Đầu số & content groups
    chart_ids = {c["chart_id"] for c in report.skill_results["chart_power"].chart_specs}
    assert "chart_sentiment_donut" not in chart_ids
    assert {"chart_content_groups", "chart_lottery_dau", "chart_lottery_top_last2", "chart_field_coverage"}.issubset(chart_ids)

    # Data bug doctor splits concatenated prizes into _parsed_prizes without spamming price/rating nulls
    bug_res = report.skill_results["data_bug_doctor"]
    assert any(i["issue_type"] == "concatenated_prizes" for i in bug_res.structured_data["issues"])
    assert not any(i["field"] in {"price", "rating"} for i in bug_res.structured_data["issues"])

    # Forecast prediction computes descriptive bounds on Giải 8 & ĐB last-2
    fc = report.skill_results["forecast_prediction"]
    assert fc.applicability == "applicable"
    assert len(fc.structured_data["scenarios"]) == 2

    # Published Markdown & HTML put diagnostics in collapsible <details> and render HTML tables (not raw <pre>)
    md = Path(report.exported_files["markdown"]).read_text(encoding="utf-8")
    html = Path(report.exported_files["html"]).read_text(encoding="utf-8")
    assert "<details><summary>Show technical diagnostics" in md
    assert "<details class=\"diag-box\">" in html
    assert "<table><thead><tr>" in html
    assert "930332" in md


def test_markdown_html_renderer_escapes_xss():
    rendered = ReportPublisher._render_markdown_safe_html(
        "### <script>alert(1)</script>\n\n| Col | Link |\n| --- | --- |\n| **safe** | [click](javascript:alert(1)) |"
    )
    assert "<script>" not in rendered
    assert "javascript:alert" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<strong>safe</strong>" in rendered
