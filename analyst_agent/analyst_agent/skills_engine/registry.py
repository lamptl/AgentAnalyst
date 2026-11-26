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
        description="Báo cáo điều hành tổng hợp: tóm tắt bức tranh toàn cảnh, bảng KPI định lượng, phân bố nguồn và khuyến nghị chiến lược.",
        system_instruction="Produce an executive-grade report with headline KPIs, key takeaways, source domain breakdown, and strategic summary.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="trend_analysis",
        name="Trend & Pattern Deep-Dive",
        category="analytics",
        description="Phân tích xu hướng chủ đạo, cụm chủ đề nóng, phân phối giá/điểm số và các tín hiệu thị trường lặp lại.",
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
        description="Tự động sinh bộ biểu đồ phân tích tương tác (Bar, Line, Doughnut, Distribution, Pareto) và xuất Dashboard Chart.js.",
        system_instruction="Design rich Chart.js data visualizations from the dataset's numeric metrics, categories, and keyword distributions.",
        produces_html_artifact=True,
    ),
    SkillSpec(
        skill_id="data_bug_doctor",
        name="Data Bug Doctor & Anomaly Repair",
        category="data_quality",
        description="Phát hiện bản ghi lỗi, thiếu trường, sai định dạng, outlier dị biệt và tự động làm sạch/vá lỗi ra repaired_data.json.",
        system_instruction="Audit every record for missing values, malformed formats, schema drift, and statistical outliers; output a repair log and cleaned dataset.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="ui_ux_designer",
        name="Data-Driven UI/UX & Prototype Designer",
        category="design_ui",
        description="Từ cấu trúc data cào về, thiết kế kiến trúc màn hình, Design Tokens, bộ Filter/Card/Table và sinh file ui_prototype.html chạy được ngay.",
        system_instruction="Design a production-ready UI/UX architecture (Design Tokens, Filters, Search, Cards, Detail Drawer) tailored to display this exact dataset.",
        produces_html_artifact=True,
    ),
    SkillSpec(
        skill_id="project_improver",
        name="Project Improver & Gap Backlog",
        category="engineering",
        description="Đối chiếu 1-1 dữ liệu cào về với Reference Project (hoặc chuẩn ngành) để lập Gap Matrix và Backlog cải tiến P0/P1/P2.",
        system_instruction="Compare scraped evidence 1-on-1 against the Reference Project, highlight feature/architecture gaps, and create P0/P1/P2 engineering tickets.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="slide_deck_builder",
        name="Interactive Slide Deck Builder",
        category="presentation",
        description="Tự động biên tập bộ Slide thuyết trình (8-10 slides) và xuất file trình chiếu tương tác slide_deck.html (hỗ trợ phím mũi tên).",
        system_instruction="Create a structured 8-slide executive presentation deck (Title, Context, Key Numbers, Top Trends, Gap Matrix, Action Roadmap, Q&A).",
        produces_html_artifact=True,
    ),
    SkillSpec(
        skill_id="competitor_intel",
        name="Competitor Battlecard & SWOT Matrix",
        category="strategy",
        description="Phân tích ma trận SWOT (Điểm mạnh, Điểm yếu, Cơ hội, Thách thức), định vị giá và lợi thế cạnh tranh.",
        system_instruction="Build a SWOT matrix and competitive battlecard comparing domains/items in the dataset.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="seo_content_strategist",
        name="SEO & Content Strategy Matrix",
        category="strategy",
        description="Bóc tách cụm từ khóa trọng tâm, khoảng trống nội dung (Content Gaps), cấu trúc Topic Cluster và đề xuất bài viết.",
        system_instruction="Extract high-intent keyword clusters, content gaps, and a prioritized editorial plan grounded in the scraped items.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="knowledge_graph_rag",
        name="Knowledge Graph & RAG Q&A Dataset",
        category="analytics",
        description="Trích xuất sơ đồ đồ thị thực thể (Mermaid Entity Graph) và bộ câu hỏi-trả lời RAG/FAQ kèm trích dẫn _meta.source_url.",
        system_instruction="Construct an Entity-Relationship Mermaid diagram and a grounded Q&A knowledge base citing exact _meta.source_url links.",
        produces_html_artifact=False,
    ),
    SkillSpec(
        skill_id="automation_alert_rules",
        name="Monitoring & Alert Rules Generator",
        category="engineering",
        description="Sinh bộ quy tắc cảnh báo tự động (ngưỡng biến động giá, từ khóa nóng, cảnh báo lỗi trang) để gắn vào Cron/Webhook.",
        system_instruction="Define deterministic monitoring & alerting rules (threshold triggers, anomaly alerts, cron schedules) based on dataset metrics.",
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
