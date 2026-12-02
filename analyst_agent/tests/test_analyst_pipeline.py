from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.buffer.refinery import RefineryBufferAgent
from analyst_agent.config.models import (
    ActionItem,
    AnalysisGoalType,
    AnalysisMode,
    AnalysisRequest,
    EvidenceRef,
    GapComparisonItem,
    TrendFinding,
)
from analyst_agent.config.settings import AnalystSettings
from analyst_agent.mcp_server import handle_mcp_request
from analyst_agent.specialists.llm_client import AnalystLLMClient, LLMCallResult
from analyst_agent.verifier.judge import GroundingVerifierAgent



def reference_project(tmp_path: Path) -> Path:
    root = tmp_path / "scraper_agent"
    root.mkdir(exist_ok=True)
    (root / "README.md").write_text("# Scraper\n- CSS selector caching\n- DataQualityJudge\n", encoding="utf-8")
    (root / "pyproject.toml").write_text('[project]\nname = "scraper-agent"\ndependencies = ["fastapi"]\n', encoding="utf-8")
    return root

SAMPLE_SCRAPER_REPORT = {
    "job_id": "job_demo_001",
    "status": "completed",
    "effective_mode": "llm",
    "seed_urls": ["https://market.example.com/tools"],
    "extraction_prompt": "Extract tool name, price, rating, and summary",
    "items": [
        {
            "name": "CrawlMaster Pro",
            "price": "$49.00",
            "rating": "4.8/5",
            "summary": "Cloud browser scraper with webhook triggers and scheduled cron runs",
            "_meta": {
                "item_index": 1,
                "page_index": 1,
                "source_url": "https://market.example.com/tools?page=1",
                "seed_url": "https://market.example.com/tools",
                "domain": "market.example.com",
                "extraction_method": "llm",
                "content_hash": "hash_item_000001",
            },
        },
        {
            "name": "DataPulse Enterprise",
            "price": "$199.00",
            "rating": "4.5/5",
            "summary": "Enterprise web data extraction with automatic schema drift alerts",
            "_meta": {
                "item_index": 2,
                "page_index": 1,
                "source_url": "https://market.example.com/tools?page=1",
                "seed_url": "https://market.example.com/tools",
                "domain": "market.example.com",
                "extraction_method": "llm",
                "content_hash": "hash_item_000002",
            },
        },
        {
            "name": "FastFetch Lite",
            "price": "$19.00",
            "rating": "4.1/5",
            "summary": "Lightweight headless crawler with fast CSS selector caching",
            "_meta": {
                "item_index": 3,
                "page_index": 2,
                "source_url": "https://market.example.com/tools?page=2",
                "seed_url": "https://market.example.com/tools",
                "domain": "market.example.com",
                "extraction_method": "deterministic",
                "content_hash": "hash_item_000003",
            },
        },
        # Duplicate of item 1 on page 2 (same content_hash) -> should be removed by Stage 1 Buffer
        {
            "name": "CrawlMaster Pro",
            "price": "$49.00",
            "rating": "4.8/5",
            "summary": "Cloud browser scraper with webhook triggers and scheduled cron runs",
            "_meta": {
                "item_index": 4,
                "page_index": 2,
                "source_url": "https://market.example.com/tools?page=2",
                "seed_url": "https://market.example.com/tools",
                "domain": "market.example.com",
                "extraction_method": "deterministic",
                "content_hash": "hash_item_000001",
            },
        },
    ],
}


def test_stage1_refinery_number_parsing_and_dedup(tmp_path: Path):
    assert RefineryBufferAgent.parse_number("22.990.000đ") == 22990000.0
    assert RefineryBufferAgent.parse_number("$1,299.50") == 1299.5
    assert RefineryBufferAgent.parse_number("1.5k views") == 1500.0
    assert RefineryBufferAgent.parse_number("4.8/5") == 4.8

    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps(SAMPLE_SCRAPER_REPORT), encoding="utf-8")

    refinery = RefineryBufferAgent()
    items, summary = refinery.refine_and_summarize([str(data_file)])

    assert summary.raw_items_count == 4
    assert summary.unique_items_count == 3
    assert summary.duplicates_removed == 1
    assert "price_num" in summary.numeric_stats
    assert summary.numeric_stats["price_num"].min == 19.0
    assert summary.numeric_stats["price_num"].max == 199.0
    assert summary.numeric_stats["price_num"].median == 49.0
    assert "https://market.example.com/tools?page=1" in summary.url_index


@pytest.mark.asyncio
async def test_standalone_zero_api_key_pipeline(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    job_dir = tmp_path / "job_demo_001"
    job_dir.mkdir()
    (job_dir / "data.json").write_text(json.dumps(SAMPLE_SCRAPER_REPORT), encoding="utf-8")

    settings = AnalystSettings(
        _env_file=None,
        output_dir=tmp_path / "analyst_outputs",
        gemini_api_key=None,
        openai_api_key=None,
        anthropic_api_key=None,
    )
    agent = DataAnalystAgent(settings=settings)
    req = AnalysisRequest(
        data_sources=[str(job_dir)],
        goal="Analyze pricing trends and top product features",
        goal_type=AnalysisGoalType.TREND_ANALYSIS,
        mode=AnalysisMode.AUTO,
    )
    report = await agent.run(req, analysis_id="test_standalone_01")

    assert report.status == "completed_with_warnings"
    assert any("No AI connection" in w for w in report.warnings)
    assert report.effective_mode == "deterministic_only"
    assert report.verification.passed is True
    assert report.verification.score == 100.0
    assert len(report.trends) >= 2
    assert all(len(t.evidence) >= 1 for t in report.trends)
    for fmt in ("json", "markdown", "html"):
        assert Path(report.exported_files[fmt]).exists()


class FakeSelfHealingLLMClient(AnalystLLMClient):
    """Simulates an LLM that produces a broken citation on Round 0, then fixes it on Self-Healing Round 1."""

    def __init__(self) -> None:
        self._model = "fake/gemini-2.5-flash"
        self.trend_calls = 0

    async def complete_json(self, system_prompt: str, user_prompt: str, timeout_s: float = 35.0) -> LLMCallResult:
        if "Stage 2" in system_prompt:
            return LLMCallResult(
                data={
                    "forest_view_summary": "3 competitor scraping tools analyzed against Reference Project.",
                    "root_themes": ["pricing", "webhooks", "schema_drift"],
                    "deep_dive_candidate_urls": ["https://market.example.com/tools?page=1"],
                    "specialist_instructions": {"trend_agent": "Focus on pricing", "improvement_agent": "Compare features"},
                },
                prompt_tokens=120,
                completion_tokens=60,
                cost_usd=0.0001,
            )
        if "Stage 3B" in system_prompt:
            return LLMCallResult(
                data={
                    "enrichments": [
                        {"item_index": 1, "category": "cloud_scraper", "sentiment": "positive", "keywords": ["webhook", "cron"]},
                        {"item_index": 2, "category": "enterprise", "sentiment": "positive", "keywords": ["schema_drift"]},
                        {"item_index": 3, "category": "lightweight", "sentiment": "neutral", "keywords": ["css_cache"]},
                    ]
                },
                prompt_tokens=100,
                completion_tokens=50,
                cost_usd=0.0001,
            )
        if "Stage 3A" in system_prompt:
            self.trend_calls += 1
            return LLMCallResult(
                data={
                    "trends": [
                        {
                            "title": "Mid-to-Enterprise Pricing Spread ($19 - $199)",
                            "category": "trend",
                            "description": "Competitors tier pricing around automation & schema drift alerts.",
                            "impact_level": "high",
                            "metric_support": "min=19.0, median=49.0, max=199.0",
                            "metric_field": "price_num",
                            "evidence": [
                                {"item_index": 999 if self.trend_calls == 1 else 1, "source_url": "https://market.example.com/tools?page=1", "snippet": "$49.00"},
                                {"item_index": 2, "source_url": "https://market.example.com/tools?page=1", "snippet": "$199.00"},
                            ],
                        }
                    ]
                },
                prompt_tokens=150,
                completion_tokens=80,
                cost_usd=0.0002,
            )
        if "Data Processing Skill Agent" in system_prompt:
            return LLMCallResult(data={
                "summary": "Sample pricing insight.",
                "markdown_content": "CrawlMaster Pro costs $49.00 [Item #1](https://market.example.com/tools?page=1)",
                "key_points": [],
            })
        # Stage 3C Gap & Improvement
        return LLMCallResult(
            data={
                "executive_summary": "Compared 3 market tools against Reference Project scraper_agent.",
                "gap_matrix": [
                    {
                        "dimension": "Schema Drift Alerts & Scheduled Webhooks",
                        "market_or_scraped_state": "CrawlMaster Pro & DataPulse offer webhook triggers and drift alerts.",
                        "reference_project_state": "scraper_agent has CSS selector caching and DataQualityJudge.",
                        "gap_severity": "opportunity",
                        "evidence": [{"item_index": 1, "source_url": "https://market.example.com/tools?page=1"}],
                    }
                ],
                "action_items": [
                    {
                        "priority": "P0",
                        "title": "Add Webhook Notification & Schema Drift Detector",
                        "rationale": "Top-rated tools ($49-$199) highlight webhook triggers and drift alerts.",
                        "proposed_action": "Extend DataQualityJudge and ReportBuilder to emit webhook callbacks.",
                        "target_module_or_area": "scraper_agent/extractor/judge.py",
                        "expected_impact": "Brings enterprise monitoring parity.",
                        "evidence": [{"item_index": 2, "source_url": "https://market.example.com/tools?page=1"}],
                    }
                ],
            },
            prompt_tokens=200,
            completion_tokens=110,
            cost_usd=0.0003,
        )


@pytest.mark.asyncio
async def test_comparative_pipeline_with_reference_project(tmp_path: Path):
    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps(SAMPLE_SCRAPER_REPORT), encoding="utf-8")

    # Point Reference Project to the real scraper_agent folder
    ref_proj_dir = reference_project(tmp_path)

    settings = AnalystSettings(_env_file=None, output_dir=tmp_path / "analyst_outputs")
    agent = DataAnalystAgent(settings=settings, llm_client=FakeSelfHealingLLMClient())

    req = AnalysisRequest(
        data_sources=[str(data_file)],
        goal="Compare competitor tools with our scraper_agent project and propose improvements",
        goal_type=AnalysisGoalType.IMPROVEMENT_PROPOSAL,
        mode=AnalysisMode.LLM,
        reference_project_path=str(ref_proj_dir),
    )
    report = await agent.run(req, analysis_id="test_with_ref_proj")

    assert report.status == "completed_with_warnings"
    assert report.verification.unchecked_sections
    assert report.self_healing_rounds_used == 1
    assert report.reference_project is not None
    assert report.reference_project.name == "scraper_agent"
    assert "Python" in report.reference_project.tech_stack
    assert report.verification.passed is True
    assert report.verification.score == 100.0
    assert len(report.gap_matrix) == 1
    assert len(report.action_items) == 1
    assert report.action_items[0].priority == "P0"
    assert report.action_items[0].target_module_or_area == "scraper_agent/extractor/judge.py"
    assert report.enriched_items[0]["_analysis"]["category"] == "cloud_scraper"


def test_stage4_verifier_never_fabricates_replacement_evidence(tmp_path: Path):
    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps(SAMPLE_SCRAPER_REPORT), encoding="utf-8")
    items, summary = RefineryBufferAgent().refine_and_summarize([str(data_file)])

    # Create a trend with a nonexistent item_index=99 and an ungrounded action item
    bad_trends = [
        TrendFinding(
            title="Hallucinated Citation Trend",
            description="Claim with invalid item_index 99",
            evidence=[EvidenceRef(item_index=99, source_url="https://fake.url/not-in-data")],
        )
    ]
    bad_actions = [
        ActionItem(
            priority="P1",
            title="Ungrounded Action",
            rationale="No evidence provided",
            proposed_action="Do something",
            evidence=[],
        )
    ]

    v_fail = GroundingVerifierAgent.verify(items, summary, bad_trends, [], bad_actions)
    assert v_fail.passed is False
    assert v_fail.score < 100.0
    assert len(v_fail.invalid_citations) == 1
    assert len(v_fail.ungrounded_claims) == 1
    assert v_fail.healing_instructions is not None

    # A mechanical fallback must preserve the rejected evidence, not fabricate support.
    healed_trends, healed_gaps, healed_actions = GroundingVerifierAgent.deterministic_self_heal(
        items, bad_trends, [], bad_actions
    )
    v_pass = GroundingVerifierAgent.verify(items, summary, healed_trends, healed_gaps, healed_actions)
    assert v_pass.passed is False
    assert healed_trends[0].evidence[0].item_index == 99
    assert healed_actions[0].evidence == []


@pytest.mark.asyncio
async def test_mcp_server_tools(tmp_path: Path, monkeypatch):
    test_settings = AnalystSettings(_env_file=None, data_dir=tmp_path / "d", output_dir=tmp_path / "o")
    monkeypatch.setattr("analyst_agent.mcp_server.SkillRegistry", lambda: __import__("analyst_agent.skills_engine.registry", fromlist=["SkillRegistry"]).SkillRegistry(settings=test_settings))

    init_resp = await handle_mcp_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "data-analyst-agent"

    list_resp = await handle_mcp_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert list_resp is not None
    names = [t["name"] for t in list_resp["result"]["tools"]]
    assert "run_end_to_end_pipeline" in names
    assert "analyze_scraped_data" in names
    assert "list_data_skills" in names
    assert "create_custom_data_skill" in names
    assert "list_available_scrape_jobs" in names

    # Call list_data_skills via MCP
    sk_resp = await handle_mcp_request(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_data_skills", "arguments": {}}}
    )
    assert sk_resp is not None
    skills_payload = json.loads(sk_resp["result"]["content"][0]["text"])
    assert len(skills_payload["skills"]) >= 12


@pytest.mark.asyncio
async def test_all_12_skills_and_custom_skill_on_same_datasource(tmp_path: Path):
    from analyst_agent.config.models import SkillSpec
    from analyst_agent.skills_engine.registry import BUILTIN_SKILLS

    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps(SAMPLE_SCRAPER_REPORT), encoding="utf-8")

    settings = AnalystSettings(
        _env_file=None,
        data_dir=tmp_path / "analyst_data",
        output_dir=tmp_path / "analyst_outputs",
    )
    emitted_events = []

    async def _on_event(ev):
        emitted_events.append(ev)

    all_12_ids = [s.skill_id for s in BUILTIN_SKILLS]
    custom_skill = SkillSpec(
        skill_id="pricing_psychologist",
        name="Pricing Psychology Auditor",
        category="custom",
        description="Analyze pricing tiers and psychological price anchoring",
        system_instruction="Evaluate price points ($19, $49, $199) for decoy and tiering strategy.",
        builtin=False,
    )

    agent = DataAnalystAgent(settings=settings, event_callback=_on_event)
    req = AnalysisRequest(
        data_sources=[str(data_file)],
        goal="Run all 12 built-in skills plus custom skill on the same dataset",
        skills=all_12_ids,
        scenario_metric="price_num",
        custom_skills=[custom_skill],
        mode=AnalysisMode.DETERMINISTIC_ONLY,
        reference_project_path=str(reference_project(tmp_path)),
    )
    report = await agent.run(req, analysis_id="test_multi_skill_13")

    assert report.status == "completed_with_warnings"
    assert report.skill_results["pricing_psychologist"].applicability == "requires_input"
    # All 12 built-in skills + 1 custom skill executed on the same data source!
    assert len(report.skill_results) == len(all_12_ids) + 1
    assert "pricing_psychologist" in report.skill_results
    assert len(report.skill_results["chart_power"].chart_specs) >= 3

    # Verify interactive HTML and JSON artifacts generated by the skills
    for expected_artifact in (
        "charts_dashboard_html",
        "slide_deck_html",
        "ui_prototype_html",
        "repaired_data_json",
        "alert_rules_json",
        "json",
        "markdown",
        "html",
    ):
        assert expected_artifact in report.exported_files
        assert Path(report.exported_files[expected_artifact]).exists()

    # Verify granular live log events were emitted for stages and skills
    assert len(emitted_events) >= 15
    stages_seen = {e.stage for e in emitted_events}
    assert "stage1_buffer" in stages_seen
    assert "stage2_coordinator" in stages_seen
    assert "skill:chart_power" in stages_seen
    assert "skill:slide_deck_builder" in stages_seen
    assert "skill:pricing_psychologist" in stages_seen
    assert "stage4_verifier" in stages_seen


@pytest.mark.asyncio
async def test_web_ui_and_api_endpoints(tmp_path: Path, monkeypatch):
    from analyst_agent import api

    test_settings = AnalystSettings(
        _env_file=None,
        data_dir=tmp_path / "api_data",
        output_dir=tmp_path / "api_outputs",
        allowed_source_roots=[tmp_path],
    )
    monkeypatch.setattr(api, "settings", test_settings)

    html_resp = await api.web_ui()
    assert html_resp.status_code == 200
    assert "<title>Data Analyst Workbench</title>" in html_resp.body.decode("utf-8")

    defaults = await api.config_defaults()
    assert len(defaults["skills"]) >= 12

    from analyst_agent.config.models import SkillSpec
    saved_res = await api.add_custom_skill(
        SkillSpec(
            skill_id="ux_copy_reviewer",
            name="UX Copy Reviewer",
            category="custom",
            description="Audit product summaries and microcopy",
            builtin=False,
        )
    )
    assert saved_res["skill"]["skill_id"] == "ux_copy_reviewer"
    assert any(s["skill_id"] == "ux_copy_reviewer" for s in saved_res["skills"])

    # Test Option 3: Browser file upload (.csv) & local filesystem browser
    csv_content = "name,price,rating,url\nTool Alpha,$29.00,4.7/5,https://alpha.example.com/p1\nTool Beta,$79.00,4.9/5,https://beta.example.com/p2\n"
    upload_res = await api.upload_external_source(
        api.BrowserFileUploadPayload(filename="external_tools.csv", content=csv_content)
    )
    assert Path(upload_res["saved_path"]).exists()

    # Verify RefineryBufferAgent loads the uploaded CSV and attaches _meta.source_url
    items, summary = RefineryBufferAgent().refine_and_summarize([upload_res["saved_path"]])
    assert summary.unique_items_count == 2
    assert items[0]["_meta"]["source_url"] == "https://alpha.example.com/p1"
    assert items[0]["price_num"] == 29.0

    browse_res = await api.browse_local_filesystem(path=str(tmp_path))
    assert browse_res["current_path"] == str(tmp_path.resolve())


@pytest.mark.asyncio
async def test_embedded_plus_scrape_task_configs_in_pipeline(tmp_path: Path):
    from analyst_agent.config.models import EmbeddedScrapeTaskConfig, PipelineTaskRequest, TaskStepStatus
    from analyst_agent.pipeline import TaskManagerAgent

    settings = AnalystSettings(
        _env_file=None,
        data_dir=tmp_path / "d_plus",
        output_dir=tmp_path / "o_plus",
    )
    progress_values = []

    async def _on_ev(ev):
        if ev.progress_pct is not None:
            progress_values.append(ev.progress_pct)

    manager = TaskManagerAgent(
        settings=settings,
        llm_client=FakeSelfHealingLLMClient(),
        scraper_agent_instance=FakeScraperAgent(tmp_path),
        event_callback=_on_ev,
    )

    req = PipelineTaskRequest(
        scrape_tasks=[
            EmbeddedScrapeTaskConfig(
                task_label="Competitor Pricing Scrape #1",
                urls=["https://market.example.com/tools"],
                extract_mode="auto",
                prompt="Extract tools and pricing",
                max_pages=2,
            ),
            EmbeddedScrapeTaskConfig(
                task_label="Competitor Reviews Scrape #2",
                urls=["https://market.example.com/reviews"],
                extract_mode="markdown_only",
                max_pages=1,
            ),
        ],
        goal="Combine two '+' scrape tasks and run multi-skill analysis",
        skills=["executive_report", "chart_power", "slide_deck_builder"],
        export_formats=["json", "markdown", "html", "csv"],
        mode=AnalysisMode.LLM,
    )
    res = await manager.run_task(req, task_id="plus_scrape_test")
    assert res.status == "completed_with_warnings"
    assert all(s.status == TaskStepStatus.COMPLETED for s in res.steps)
    assert res.analysis_report is not None
    assert "csv" in res.analysis_report.exported_files
    assert Path(res.analysis_report.exported_files["csv"]).exists()
    assert 100 in progress_values




class FakeScraperAgent:
    """Simulates WebScrapingAgent for end-to-end TaskManagerAgent testing."""

    def __init__(self, tmp_path: Path) -> None:
        self._tmp = tmp_path

    async def run(self, request: Any, job_id: str = "scrape_job_e2e") -> Any:
        out_dir = self._tmp / job_id
        out_dir.mkdir(parents=True, exist_ok=True)
        data_file = out_dir / "data.json"
        data_file.write_text(json.dumps(SAMPLE_SCRAPER_REPORT), encoding="utf-8")

        class _DummyTelemetry:
            pages_succeeded = 2

        class _DummyCrawlReport:
            def __init__(self) -> None:
                self.job_id = job_id
                self.items = SAMPLE_SCRAPER_REPORT["items"]
                self.telemetry = _DummyTelemetry()
                self.output_dir = str(out_dir)
                self.exported_files = {"json": str(data_file)}

        return _DummyCrawlReport()


@pytest.mark.asyncio
async def test_end_to_end_task_manager_agent(tmp_path: Path):
    from analyst_agent.config.models import PipelineTaskRequest, TaskStepStatus
    from analyst_agent.pipeline import TaskManagerAgent

    settings = AnalystSettings(_env_file=None, output_dir=tmp_path / "task_outputs")
    recorded_events = []

    async def _on_step(step):
        recorded_events.append((step.step_id, step.status.value))

    manager = TaskManagerAgent(
        settings=settings,
        llm_client=FakeSelfHealingLLMClient(),
        scraper_agent_instance=FakeScraperAgent(tmp_path),
        step_callback=_on_step,
    )

    task_req = PipelineTaskRequest(
        urls=["https://market.example.com/tools"],
        goal="Scrape competitor tools, analyze pricing trends, and propose P0 improvements for scraper_agent",
        goal_type=AnalysisGoalType.IMPROVEMENT_PROPOSAL,
        mode=AnalysisMode.LLM,
        reference_project_path=str(reference_project(tmp_path)),
    )

    result = await manager.run_task(task_req, task_id="e2e_master_01")

    assert result.status == "completed_with_warnings"
    assert result.scrape_job_id == "scrape_e2e_master_01"
    assert len(result.steps) == 6
    assert all(s.status == TaskStepStatus.COMPLETED for s in result.steps)
    assert result.analysis_report is not None
    assert result.analysis_report.verification.passed is True
    assert result.manifest_path is not None
    assert Path(result.manifest_path).exists()
    assert len(recorded_events) >= 7

