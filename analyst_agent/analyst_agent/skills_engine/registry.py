from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

from analyst_agent.config.models import SkillSpec
from analyst_agent.config.settings import AnalystSettings, get_analyst_settings

BUILTIN_SKILLS: List[SkillSpec] = [
    SkillSpec(
        skill_id="executive_report",
        name="Executive Report & KPI Digest",
        category="reporting",
        description="Create an executive summary with key performance indicators, source distribution, and strategic recommendations.",
        system_instruction="Produce an executive-grade report with headline KPIs, key takeaways, source domain breakdown, and strategic summary.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="trend_analysis",
        name="Trend & Pattern Deep-Dive",
        category="analytics",
        description="Analyze key trends, topic clusters, price and score distributions, and recurring market signals.",
        system_instruction="Analyze recurring patterns, topic clusters, price/metric distributions, and emerging market signals grounded in _meta.source_url.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="forecast_prediction",
        name="Descriptive Scenario Bounds",
        category="forecasting",
        description="Summarize observed P25 / median / P75 for an explicitly selected numeric metric; no predictive probabilities.",
        system_instruction="Report descriptive quartile bounds only. Do not invent probabilities, growth rates or future values.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="chart_power",
        name="Chart Power (Interactive BI Charts)",
        category="visualization",
        description="Create interactive analytical charts and export a Chart.js dashboard as charts_dashboard.html.",
        system_instruction="Design rich Chart.js data visualizations from the dataset's numeric metrics, categories, and keyword distributions.",
        produces_html_artifact=True,
    ),
    SkillSpec(
        skill_id="data_bug_doctor",
        name="Data Bug Doctor & Anomaly Repair",
        category="data_quality",
        description="Validate dataset quality and export reviewed records. Crash telemetry checks missing evidence and inconsistent counts without imputing observations or treating high impact as a data error.",
        system_instruction="Audit every record for missing values, malformed formats, schema drift, and statistical outliers; output a repair log and cleaned dataset.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="ui_ux_designer",
        name="Data-Driven UI/UX & Prototype Designer",
        category="design_ui",
        description="Design a UI around the dataset, with design tokens, filters, cards, and tables, and export a working ui_prototype.html.",
        system_instruction="Design an interactive dataset exploration prototype. State user-journey assumptions and validation still needed; do not claim production readiness.",
        produces_html_artifact=True,
    ),
    SkillSpec(
        skill_id="project_improver",
        name="Project Improver & Gap Backlog",
        category="engineering",
        description="Compare collected evidence with a reference project or industry benchmarks to produce a gap analysis and a prioritized P0/P1/P2 improvement backlog.",
        system_instruction="Compare scraped evidence directly with the reference project, identify feature and architecture gaps, and create prioritized P0/P1/P2 engineering tickets.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="slide_deck_builder",
        name="Interactive Slide Deck Builder",
        category="presentation",
        description="Build an executive presentation and export an interactive slide_deck.html with keyboard navigation.",
        system_instruction="Create a concise decision-focused presentation using observed impact, evidence status, required actions, and limitations. Do not add market claims to operational datasets.",
        produces_html_artifact=True,
    ),
    SkillSpec(
        skill_id="competitor_intel",
        name="Competitor Battlecard & SWOT Matrix",
        category="strategy",
        description="Assess strengths, weaknesses, opportunities, and threats, along with pricing position and competitive advantages.",
        system_instruction="Compare only evidenced product attributes. Distinguish observed coverage from competitive advantage; mark unsupported SWOT conclusions as unknown.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="seo_content_strategist",
        name="SEO & Content Strategy Matrix",
        category="strategy",
        description="Identify keyword clusters, content gaps, and topic groups, then recommend editorial priorities.",
        system_instruction="Identify observed topic candidates. Do not equate text frequency with search demand or intent; require audience and existing-content evidence before prioritizing content gaps.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="knowledge_graph_rag",
        name="Knowledge Graph & RAG Q&A Dataset",
        category="analytics",
        description="Create a Mermaid entity graph and a question-and-answer dataset for RAG or FAQs, with _meta.source_url citations.",
        system_instruction="Construct an Entity-Relationship Mermaid diagram and a grounded Q&A knowledge base citing exact _meta.source_url links.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="automation_alert_rules",
        name="Monitoring & Alert Rules Generator",
        category="engineering",
        description="Prepare monitoring specifications with metric direction, baseline requirements, and activation conditions. Rules remain disabled until the required evidence and thresholds are supplied.",
        system_instruction="Specify actionable monitoring rules with valid metric direction, baseline, sample size, and release scope. Never infer temporal spikes from cross-sectional quartiles or enable rules with missing inputs.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="isolated_bugfix",
        name="Isolated Bug Repair & Reviewed Apply",
        category="engineering",
        description="Triage bug groups, investigate and repair code in an isolated repository snapshot, run tests, and prepare a reviewed patch. Apply to the source project only after explicit confirmation.",
        system_instruction="Prepare evidence-based repairs in an isolated snapshot. Preserve the original working tree and index. Report actual test results, blockers, and a reviewable diff; never apply automatically.",
        produces_html_artifact=False,
    ),
]


class SkillRegistry:
    """Manages built-in and user-defined custom Data Processing Skills."""

    def __init__(self, settings: Optional[AnalystSettings] = None) -> None:
        self._settings = settings or get_analyst_settings()
        self._settings.ensure_dirs()
        self._custom_file: Path = self._settings.data_dir / "custom_skills.json"

    def list_all(self, extra_custom: Optional[List[SkillSpec]] = None) -> List[SkillSpec]:
        by_id: Dict[str, SkillSpec] = {s.skill_id: s for s in BUILTIN_SKILLS}
        for cs in self.load_custom_skills():
            by_id[cs.skill_id] = cs
        for ex in extra_custom or []:
            by_id[ex.skill_id] = ex
        return list(by_id.values())

    def get_map(self, extra_custom: Optional[List[SkillSpec]] = None) -> Dict[str, SkillSpec]:
        return {s.skill_id: s for s in self.list_all(extra_custom=extra_custom)}

    def load_custom_skills(self) -> List[SkillSpec]:
        if not self._custom_file.exists():
            return []
        try:
            raw = json.loads(self._custom_file.read_text(encoding="utf-8"))
            return [SkillSpec(**item) for item in raw if isinstance(item, dict)]
        except Exception:
            return []

    def save_custom_skill(self, spec: SkillSpec) -> SkillSpec:
        slug = re.sub(r"[^a-z0-9_]+", "_", spec.skill_id.lower()).strip("_") or "custom_skill"
        normalized = spec.model_copy(update={"skill_id": slug, "builtin": False})
        existing = {s.skill_id: s for s in self.load_custom_skills()}
        existing[slug] = normalized
        self._custom_file.write_text(
            json.dumps([s.model_dump(mode="json") for s in existing.values()], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return normalized

    def delete_custom_skill(self, skill_id: str) -> bool:
        existing = {s.skill_id: s for s in self.load_custom_skills()}
        if skill_id not in existing:
            return False
        existing.pop(skill_id)
        self._custom_file.write_text(
            json.dumps([s.model_dump(mode="json") for s in existing.values()], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return True
