"""Domain-specific skill deliverables built from observed crash telemetry."""
from __future__ import annotations

import json
from pathlib import Path

from analyst_agent.config.models import SkillOutputResult
from analyst_agent.skills_engine.telemetry import STATUS_NOTE, cell, crash_profile, evidence


def result_for_crashes(spec, items, output_dir: Path):
    profile = crash_profile(items)
    if not profile:
        return None
    common = dict(skill_id=spec.skill_id, skill_name=spec.name, category=spec.category, evidence=evidence(items))
    sid = spec.skill_id
    if sid in {"competitor_intel", "seo_content_strategist", "ui_ux_designer"}:
        reason = {"competitor_intel": "Crash telemetry does not establish competitors, pricing, or market positioning.",
                  "seo_content_strategist": "Crash telemetry does not establish search demand or editorial opportunities.",
                  "ui_ux_designer": "Crash records alone do not define a product interface or its user journey."}[sid]
        return SkillOutputResult(**common, applicability="not_applicable", summary=reason,
                                 markdown_content="### Skill not applicable\n\n" + reason + " Use crash triage, impact charts, and remediation planning for this dataset.",
                                 structured_data={"profile": "crash_telemetry", "reason": reason})
    if sid == "executive_report":
        md = "### Crash triage briefing\n\n" + profile.summary() + "\n\n" + profile.impact_markdown()
        md += "\n\n### Evidence and decision limits\n" + "\n".join("- " + line for line in profile.limitations)
        return SkillOutputResult(**common, summary=profile.summary(), markdown_content=md, structured_data=profile.as_dict())
    if sid == "knowledge_graph_rag":
        qa = profile.qa()
        md = profile.graph() + "\n\n### Issue-level questions and answers\n\n"
        md += "\n\n".join(f"- **Q:** {cell(pair['question'])}\n  - **A:** {cell(pair['answer'])} "
                              f"[Item #{pair['item_index']}]({pair['source_url']})" for pair in qa)
        return SkillOutputResult(**common, summary=f"Mapped {len(items)} issue records to locations, methods, reported patch status, and affected versions.",
                                 markdown_content=md, structured_data={"qa_pairs": qa, "profile": "crash_telemetry", "limitations": profile.limitations})
    if sid == "automation_alert_rules":
        rules = [
            {"rule_id": "crash_rate_regression", "metric": "crashes_per_1000_sessions", "direction": "higher_is_worse",
             "operator": "relative_increase", "threshold": None, "enabled": False,
             "required_inputs": ["same-length baseline and current windows", "session counts", "minimum sample size", "approved threshold"],
             "description": "Alert on an increase in crash rate, normalized by sessions and scoped to platform and release."},
            {"rule_id": "new_or_regressed_issue", "metric": "issue_event_count", "direction": "higher_is_worse",
             "operator": "new_or_reopened", "threshold": None, "enabled": False,
             "required_inputs": ["stable issue IDs", "previous snapshot", "current release", "approved event threshold"],
             "description": "Detect a newly observed or reopened issue after comparing snapshots and release builds."},
            {"rule_id": "post_release_patch_validation", "metric": "events_on_fixed_build", "direction": "higher_is_worse",
             "operator": "gt", "threshold": 0, "enabled": False,
             "required_inputs": ["verified fixed build", "issue IDs", "release-scoped events"],
             "description": "Review recurrence on a build independently confirmed to contain the patch."},
        ]
        path = output_dir / "alert_rules.json"
        path.write_text(json.dumps({"rules": rules, "status": "requires_input", "limitations": profile.limitations}, indent=2), encoding="utf-8")
        md = "### Monitoring configuration requires baseline evidence\n\nNo alert is enabled from a single cross-sectional snapshot. Lower crash counts are not treated as a failure.\n\n"
        md += "\n".join(f"- **{rule['rule_id']}:** {rule['description']} Required: {', '.join(rule['required_inputs'])}." for rule in rules)
        return SkillOutputResult(**common, applicability="requires_input", summary="Prepared 3 monitoring rule specifications; activation requires baseline and release evidence.",
                                 markdown_content=md, structured_data={"rules": rules}, artifact_files={"alert_rules_json": str(path)})
    if sid == "data_bug_doctor":
        issues = profile.quality_issues()
        missing = sum(issue["issue_type"] == "missing_evidence" for issue in issues)
        error_count = len(issues) - missing
        path = output_dir / "repaired_data.json"
        path.write_text(json.dumps({"repaired_count": 0, "issues_detected": len(issues), "data_error_count": error_count,
                                    "missing_evidence_count": missing, "issues": issues, "items": items}, indent=2, ensure_ascii=False), encoding="utf-8")
        md = (f"Audited {len(items)} records: {error_count} count/consistency findings and {missing} missing-evidence findings. "
              "No telemetry values were imputed. High crash counts are impact signals, not data errors.\n\n"
              "| Item | Field | Finding | Required action |\n| :--- | :--- | :--- | :--- |\n")
        md += "\n".join(f"| {issue['item_index']} | {cell(issue['field'])} | {issue['issue_type']} | {cell(issue['repair_action'])} |" for issue in issues)
        return SkillOutputResult(**common, summary=f"Found {error_count} count/consistency findings and {missing} missing-evidence findings; original records retained.",
                                 markdown_content=md, structured_data={"issues_count": len(issues), "data_error_count": error_count,
                                                                      "missing_evidence_count": missing, "issues": issues, "repaired_count": 0},
                                 artifact_files={"repaired_data_json": str(path)})
    return None


def crash_slides(items, actions):
    profile = crash_profile(items)
    if not profile:
        return None
    return [
        {"title": "Crash impact and release decisions", "subtitle": "Observed input data; root causes and releases require verification",
         "bullets": [profile.summary()]},
        {"title": "Highest-impact crash groups", "subtitle": f"Ranked by {profile.metric}",
         "bullets": [f"{group['location']}: {group['events'].get(profile.metric, 'unknown')} events; {group['reported_status']}" for group in profile.groups[:5]]},
        {"title": "Patch verification and new fixes", "subtitle": STATUS_NOTE,
         "bullets": [f"{status}: {count} records" for status, count in profile.as_dict()["reported_patch_status"].items()]},
        {"title": "Engineering investigation plan", "subtitle": "Priorities are input-reported or provisional, not independent severity assessments",
         "bullets": [f"[{action.priority}] {action.title}. "
                     + (action.validation_steps[0] if action.validation_steps else "Reproduce and verify before choosing a fix.") for action in actions[:4]]},
        {"title": "Evidence required before release decisions", "subtitle": "Mechanical integrity does not prove goal completion",
         "bullets": profile.limitations[:4] + ["Confirm code changes, regression tests, and inclusion in the target build."]},
    ]
