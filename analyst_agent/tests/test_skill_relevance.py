"""Behavioral regressions for domain relevance, actionable evidence, and honest completion."""
import json
from copy import deepcopy
from pathlib import Path

import pytest

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.buffer.refinery import RefineryBufferAgent
from analyst_agent.config.models import AnalysisMode, AnalysisRequest
from analyst_agent.config.settings import AnalystSettings
from analyst_agent.coordinator.ref_loader import ReferenceProjectLoader
from analyst_agent.skills_engine.registry import BUILTIN_SKILLS
from analyst_agent.skills_engine.telemetry import crash_profile, reported_status
from analyst_agent.specialists.llm_client import fallback_reason
from analyst_agent.verifier.judge import GroundingVerifierAgent


@pytest.fixture
def crash_rows():
    rows = []
    for index in range(25):
        events = 100 if index == 24 else index % 3
        rows.append({
            "platform": "Android" if index == 24 else "iOS",
            "location": "package:app/features/login.dart:5",
            "method": "Login.submit", "issue_type": "Crash",
            "error_message": "Null check operator used on a null value",
            "local_code_status": "Patched locally, awaiting release" if index % 2 else "UNFIXED",
            "version_range": "1.0.4", "severity": "P1", "instance": index,
            **{f"events_{days}d": events * multiplier for days, multiplier in ((7, 1), (30, 4), (90, 12))},
            **{f"users_{days}d": min(events, 3) for days in (7, 30, 90)},
            "_meta": {"source_url": f"https://example.com/issues/{index}"},
        })
    return rows


@pytest.fixture
def reference(tmp_path):
    project = tmp_path / "app"
    project.mkdir()
    (project / "AGENTS.md").write_text("Repository instructions are not a crash fix.")
    (project / "pubspec.yaml").write_text("name: app\ndependencies:\n  flutter:\n    sdk: flutter\n  firebase_crashlytics: any\n")
    source = project / "lib/features/login.dart"
    source.parent.mkdir(parents=True)
    source.write_text("class Login {\n  void submit() {\n    // Reproduction and tests still required.\n    return;\n  }\n}\n")
    return project


@pytest.fixture
def settings(tmp_path):
    return AnalystSettings(_env_file=None, data_dir=tmp_path / "state", output_dir=tmp_path / "out")


async def analyze(rows, settings, tmp_path, **options):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(rows))
    return await DataAnalystAgent(settings=settings).run(AnalysisRequest(
        data_sources=[str(source)], mode=AnalysisMode.DETERMINISTIC_ONLY, **options))


@pytest.mark.asyncio
async def test_crash_skills_rank_both_platforms_and_separate_integrity_from_goal(crash_rows, reference, settings, tmp_path):
    original = deepcopy(crash_rows)
    report = await analyze(crash_rows, settings, tmp_path, skills=[skill.skill_id for skill in BUILTIN_SKILLS],
                           scenario_metric="events_90d", reference_project_path=str(reference),
                           goal="Find root causes, distinguish local patches from released fixes, and plan crash remediation")
    assert crash_rows == original
    assert report.verification.passed
    assert report.verification.goal_status == "partial"
    assert report.verification.goal_gaps
    assert report.status == "completed_with_warnings"
    assert {"Flutter", "Dart"}.issubset(report.reference_project.tech_stack)
    chart = next(chart for chart in report.skill_results["chart_power"].chart_specs if chart["chart_id"] == "top_events_7d")
    assert chart["datasets"][0]["data"][0] == 100
    assert chart["item_indices"][0] == 25
    assert "Android" in chart["labels"][0]
    assert chart["type"] == "bar"
    assert not any("sentiment" in chart["title"].lower() for chart in report.skill_results["chart_power"].chart_specs)
    assert all(action.target_module_or_area != "AGENTS.md" for action in report.action_items)
    assert all(action.priority != "P0" for action in report.action_items)
    assert any(action.code_references == ["lib/features/login.dart"] for action in report.action_items)
    assert any("Verify reported patch" in action.title for action in report.action_items)
    assert any("callback completion after disposal" in " ".join(action.validation_steps) for action in report.action_items)
    assert all(action.hypothesis for action in report.action_items)
    assert all(action.verification_status == "code_context_available" for action in report.action_items)
    assert all("release status remain unverified" in gap.reference_project_state for gap in report.gap_matrix)
    quality = report.skill_results["data_bug_doctor"].structured_data
    assert quality["data_error_count"] == 0
    assert quality["missing_evidence_count"] == 100
    assert quality["repaired_count"] == 0
    assert not any(issue["issue_type"] == "outlier" for issue in quality["issues"])
    for sid in ("competitor_intel", "seo_content_strategist", "ui_ux_designer"):
        assert report.skill_results[sid].applicability == "not_applicable"
        assert not report.skill_results[sid].artifact_files
    rules = report.skill_results["automation_alert_rules"]
    assert rules.applicability == "requires_input"
    assert all(rule["enabled"] is False for rule in rules.structured_data["rules"])
    assert all(rule["direction"] == "higher_is_worse" for rule in rules.structured_data["rules"])
    assert "< 0" not in rules.markdown_content
    graph = report.skill_results["knowledge_graph_rag"]
    assert len(graph.structured_data["qa_pairs"]) == len(crash_rows)
    assert "Login.submit" in graph.markdown_content
    slides = report.skill_results["slide_deck_builder"].structured_data["slides"]
    assert not any("market" in slide["title"].lower() for slide in slides)
    markdown = Path(report.exported_files["markdown"]).read_text()
    assert "**Goal completion:** `partial`" in markdown
    assert "not independently verified" in markdown
    assert "Goal gap:" in Path(report.exported_files["html"]).read_text()
    assert report.trends[0].metric_scope == "evidence"
    original_support = report.trends[0].metric_support
    report.trends[0].metric_support = "sum=99999, count=2"
    checked = GroundingVerifierAgent.verify(report.enriched_items, report.buffer_summary, report.trends,
                                            report.gap_matrix, report.action_items, report.reference_project)
    assert not checked.passed
    assert any("evidence-scoped" in finding for finding in checked.metric_errors)
    report.trends[0].metric_support = original_support
    report.action_items[0].priority = "P0"
    checked = GroundingVerifierAgent.verify(report.enriched_items, report.buffer_summary, report.trends,
                                            report.gap_matrix, report.action_items, report.reference_project)
    assert not checked.passed
    assert any("P0 priority" in finding for finding in checked.ungrounded_claims)


def test_crash_data_validation_never_imputes_counts(crash_rows, tmp_path):
    crash_rows[0].update(events_7d=-1, events_30d=20, events_90d=10, users_30d=21)
    crash_rows[1]["events_7d"] = None
    source = tmp_path / "records.json"
    source.write_text(json.dumps(crash_rows))
    rows, _ = RefineryBufferAgent().refine_and_summarize([str(source)])
    profile = crash_profile(rows)
    kinds = {finding["issue_type"] for finding in profile.quality_issues()}
    assert {"invalid_count", "inconsistent_windows", "users_exceed_events", "missing_observation"}.issubset(kinds)
    assert rows[0]["events_7d"] == -1
    assert rows[1]["events_7d"] is None
    assert "overall_unique_users" not in profile.as_dict()


@pytest.mark.parametrize("status, expected", [
    ("UNPATCHED", "unfixed"), ("not patched", "unfixed"), ("partially patched", "partially_patched"),
    ("Patched in local", "patched_pending_verification"), ("Historical", "historical"), ("Unknown", "unknown"),
])
def test_patch_labels_do_not_claim_release_verification(status, expected):
    assert reported_status({"local_code_status": status}) == expected


def test_source_matching_is_targeted_and_does_not_follow_symlinks(tmp_path, reference):
    secret = tmp_path / "outside.dart"
    secret.write_text("OUTSIDE_SOURCE_PROBE")
    (reference / "lib/features/outside.dart").symlink_to(secret)
    directory = reference / "modules/core_base/lib/src/widgets"
    directory.mkdir(parents=True)
    (directory / "view.dart").write_text("class View {}")
    (reference / "lib/features/config.properties").write_text("PRIVATE_CONFIG_PROBE")
    context = ReferenceProjectLoader.load(str(reference), related_locations=[
        "package:app/features/login.dart:5", "package:core_base/src/widgets/view.dart:1",
        "package:app/features/outside.dart:1", "../../outside.dart:1", "config.properties:1",
    ])
    assert set(context.source_code_excerpts) == {"lib/features/login.dart", "modules/core_base/lib/src/widgets/view.dart"}
    assert "5:" in context.source_code_excerpts["lib/features/login.dart"]
    assert "OUTSIDE_SOURCE_PROBE" not in json.dumps(context.model_dump())
    assert "PRIVATE_CONFIG_PROBE" not in json.dumps(context.model_dump())


@pytest.mark.asyncio
async def test_generic_negative_metrics_are_ranked_without_inventing_strategy(settings, tmp_path):
    report = await analyze([{"name": "A", "profit": -20}, {"name": "B", "profit": -1}], settings, tmp_path,
                           skills=["chart_power", "competitor_intel", "automation_alert_rules"])
    series = next(chart for chart in report.skill_results["chart_power"].chart_specs if chart["chart_id"] == "chart_series_profit")
    assert series["datasets"][0]["data"] == [-1, -20]
    assert "Not established" in report.skill_results["competitor_intel"].markdown_content
    assert all(not rule["enabled"] for rule in report.skill_results["automation_alert_rules"].structured_data["rules"])


def test_fallback_diagnostics_classify_error_without_echoing_secrets():
    reason = fallback_reason(RuntimeError("API 401 secret=DO_NOT_ECHO_THIS"))
    assert "authentication" in reason
    assert "DO_NOT_ECHO_THIS" not in reason


def test_mixed_schema_is_not_silently_treated_as_crash_data(crash_rows):
    assert crash_profile(crash_rows + [{"name": "Unrelated product", "price": 20}]) is None


@pytest.mark.asyncio
async def test_llm_cannot_replace_crash_plan_with_an_arbitrary_file(crash_rows, reference, tmp_path):
    from analyst_agent.config.models import SpecialistPlan
    from analyst_agent.specialists.improvement_agent import GapImprovementAgent
    from analyst_agent.specialists.llm_client import LLMCallResult

    source = tmp_path / "crashes.json"
    source.write_text(json.dumps(crash_rows))
    items, summary = RefineryBufferAgent().refine_and_summarize([str(source)])
    context = ReferenceProjectLoader.load(str(reference), related_locations=[row["location"] for row in items])

    class WrongTargetLLM:
        async def complete_json(self, *args, **kwargs):
            return LLMCallResult(data={
                "executive_summary": "All crashes resolved by changing documentation",
                "gap_matrix": [{"dimension": "Wrong target", "market_or_scraped_state": "crash"}],
                "action_items": [{"title": "Update documentation", "rationale": "crash", "proposed_action": "Edit AGENTS.md",
                                  "priority": "P0", "target_module_or_area": "AGENTS.md"}],
            }, prompt_tokens=10)

    agent = GapImprovementAgent(llm_client=WrongTargetLLM())
    gaps, actions, executive, tokens, _ = await agent.analyze_and_propose(
        items, summary, [], SpecialistPlan(forest_view_summary="Crash triage"), "Investigate crashes", context)
    assert tokens == 10
    assert all(action.target_module_or_area != "AGENTS.md" for action in actions)
    assert "All crashes resolved" not in executive
    assert any("unsupported code targets" in warning for warning in agent.warnings)
