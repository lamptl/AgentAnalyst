from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

from analyst_agent.agent import DataAnalystAgent
from analyst_agent.config.models import (
    AnalysisGoalType,
    AnalysisMode,
    AnalysisRequest,
    PipelineTaskRequest,
    SkillSpec,
    RemediationOptions,
)
from analyst_agent.config.settings import get_analyst_settings
from analyst_agent.pipeline import TaskManagerAgent
from analyst_agent.skills_engine.registry import BUILTIN_SKILLS, SkillRegistry

SERVER_INFO = {
    "name": "data-analyst-agent",
    "version": "0.1.0",
}
PROTOCOL_VERSION = "2024-11-05"

DEFAULT_SKILLS = ["executive_report", "trend_analysis", "chart_power", "project_improver"]
ALL_BUILTIN_SKILL_IDS = [s.skill_id for s in BUILTIN_SKILLS]


def _tool_definitions() -> List[Dict[str, Any]]:
    return [
        {
            "name": "run_end_to_end_pipeline",
            "description": (
                "Collect web data or load existing datasets, prepare records, run selected analysis skills, "
                "check source integrity, and publish reports. Each record retains _meta.source_url provenance. "
                f"Built-in skills: {', '.join(ALL_BUILTIN_SKILL_IDS)}. Custom skills are also supported."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "urls": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": [],
                        "description": "Target web URLs to scrape first.",
                    },
                    "existing_data_sources": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": [],
                        "description": "Optional existing data.json paths or scraper_agent job directories.",
                    },
                    "goal": {
                        "type": "string",
                        "default": "Analyze key trends, extract actionable insights, and propose concrete improvements.",
                    },
                    "skills": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": DEFAULT_SKILLS,
                        "description": (
                            "List of skill IDs to run on the same dataset (e.g. ['executive_report', 'trend_analysis', "
                            "'forecast_prediction', 'chart_power', 'data_bug_doctor', 'ui_ux_designer', "
                            "'project_improver', 'slide_deck_builder', 'competitor_intel', 'seo_content_strategist', "
                            "'knowledge_graph_rag', 'automation_alert_rules'])."
                        ),
                    },
                    "extraction_prompt": {"type": ["string", "null"], "default": None},
                    "goal_type": {
                        "type": "string",
                        "enum": [g.value for g in AnalysisGoalType],
                        "default": "comprehensive",
                    },
                    "mode": {
                        "type": "string",
                        "enum": [m.value for m in AnalysisMode],
                        "default": "auto",
                    },
                    "max_pages": {"type": "integer", "default": 5, "minimum": 1},
                    "max_items": {"type": ["integer", "null"], "default": None},
                    "reference_project_path": {"type": ["string", "null"], "default": None},
                    "reference_project_description": {"type": ["string", "null"], "default": None},
                    "scenario_metric": {"type": ["string", "null"], "default": None, "description": "Explicit numeric field for descriptive quartile bounds; not a forecast."},
                    "remediation": {"anyOf": [RemediationOptions.model_json_schema(), {"type": "null"}],
                                    "description": "Explicit opt-in for isolated_bugfix. Prepares a draft only; application requires separate user approval."},
                },
            },
        },
        {
            "name": "analyze_scraped_data",
            "description": (
                "Analyze one or more scraper_agent outputs (data.json files or job directories). "
                "Run built-in or custom skills, compare results with a reference project, "
                "and check _meta.source_url citation integrity."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "data_sources": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of paths to data.json files or scraper_agent job directories.",
                    },
                    "goal": {
                        "type": "string",
                        "default": "Analyze key trends, extract actionable insights, and propose concrete improvements.",
                    },
                    "skills": {
                        "type": "array",
                        "items": {"type": "string"},
                        "default": DEFAULT_SKILLS,
                        "description": f"Skills to execute together on the dataset. Available: {', '.join(ALL_BUILTIN_SKILL_IDS)}",
                    },
                    "goal_type": {
                        "type": "string",
                        "enum": [g.value for g in AnalysisGoalType],
                        "default": "comprehensive",
                    },
                    "mode": {
                        "type": "string",
                        "enum": [m.value for m in AnalysisMode],
                        "default": "auto",
                    },
                    "scenario_metric": {"type": ["string", "null"], "default": None},
                    "remediation": {"anyOf": [RemediationOptions.model_json_schema(), {"type": "null"}],
                                    "description": "Explicit opt-in for isolated_bugfix; accepts max_groups, group_ids, and test_commands."},
                    "reference_project_path": {
                        "type": ["string", "null"],
                        "default": None,
                        "description": "Optional path to local Reference Project folder or spec file for gap comparison.",
                    },
                    "reference_project_description": {
                        "type": ["string", "null"],
                        "default": None,
                    },
                },
                "required": ["data_sources"],
            },
        },
        {
            "name": "list_data_skills",
            "description": "List the built-in and custom data processing skills available in analyst-agent.",
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "create_custom_data_skill",
            "description": "Create and persist a new custom Data Processing Skill that can be combined with built-in skills on any dataset.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "skill_id": {"type": "string", "description": "Unique slug (e.g. 'pricing_psychologist')."},
                    "name": {"type": "string", "description": "Display name of the skill."},
                    "description": {"type": "string", "description": "What this skill analyzes or produces."},
                    "system_instruction": {"type": "string", "description": "Detailed prompt instructions for the skill."},
                },
                "required": ["skill_id", "name", "description"],
            },
        },
        {
            "name": "list_available_scrape_jobs",
            "description": "List available scraper_agent job output directories that contain data.json.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "outputs_dir": {"type": ["string", "null"], "default": None},
                },
            },
        },
        {
            "name": "preview_repair_draft",
            "description": "Read the exact repair diff, revision, and test results before asking the user to approve application.",
            "inputSchema": {"type": "object", "properties": {"draft_id": {"type": "string"}}, "required": ["draft_id"]},
        },
        {
            "name": "apply_repair_draft",
            "description": "Apply the exact reviewed draft to its source project. Call only after the user explicitly approves this revision. Never call automatically during analysis or repair preparation.",
            "inputSchema": {"type": "object", "properties": {"draft_id": {"type": "string"}, "revision": {"type": "string"},
                                                                "confirm": {"type": "boolean", "const": True}},
                            "required": ["draft_id", "revision", "confirm"]},
        },
    ]


async def handle_mcp_request(request: Dict[str, Any]) -> Dict[str, Any] | None:
    req_id = request.get("id")
    method = request.get("method", "")
    params = request.get("params") or {}

    if req_id is None:
        return None

    try:
        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _tool_definitions()}
        elif method == "tools/call":
            tool_name = params.get("name")
            args = params.get("arguments") or {}
            if tool_name == "run_end_to_end_pipeline":
                p_req = PipelineTaskRequest(
                    urls=args.get("urls") or [],
                    existing_data_sources=args.get("existing_data_sources") or [],
                    goal=args.get(
                        "goal",
                        "Analyze key trends, extract actionable insights, and propose concrete improvements.",
                    ),
                    skills=args.get("skills") or DEFAULT_SKILLS,
                    extraction_prompt=args.get("extraction_prompt"),
                    goal_type=AnalysisGoalType(args.get("goal_type", "comprehensive")),
                    mode=AnalysisMode(args.get("mode", "auto")),
                    max_pages=args.get("max_pages", 5),
                    max_items=args.get("max_items"),
                    reference_project_path=args.get("reference_project_path"),
                    reference_project_description=args.get("reference_project_description"),
                    scenario_metric=args.get("scenario_metric"),
                    remediation=RemediationOptions.model_validate(args["remediation"]) if args.get("remediation") else None,
                )
                manager = TaskManagerAgent()
                p_res = await manager.run_task(p_req)
                result = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(p_res.model_dump(mode="json"), ensure_ascii=False, indent=2),
                        }
                    ]
                }
            elif tool_name == "analyze_scraped_data":
                req = AnalysisRequest(
                    data_sources=args["data_sources"],
                    goal=args.get(
                        "goal",
                        "Analyze key trends, extract actionable insights, and propose concrete improvements.",
                    ),
                    skills=args.get("skills") or DEFAULT_SKILLS,
                    goal_type=AnalysisGoalType(args.get("goal_type", "comprehensive")),
                    mode=AnalysisMode(args.get("mode", "auto")),
                    reference_project_path=args.get("reference_project_path"),
                    reference_project_description=args.get("reference_project_description"),
                    scenario_metric=args.get("scenario_metric"),
                    remediation=RemediationOptions.model_validate(args["remediation"]) if args.get("remediation") else None,
                )
                agent = DataAnalystAgent()
                report = await agent.run(req)
                result = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2),
                        }
                    ]
                }
            elif tool_name in {"preview_repair_draft", "apply_repair_draft"}:
                from analyst_agent.remediation import RepairDrafts
                manager = RepairDrafts(get_analyst_settings())
                if tool_name == "preview_repair_draft":
                    payload = manager.preview(args["draft_id"])
                else:
                    payload = await asyncio.to_thread(manager.apply, args["draft_id"], args["revision"], args.get("confirm") is True)
                result = {"content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}
            elif tool_name == "list_data_skills":
                skills = [s.model_dump(mode="json") for s in SkillRegistry().list_all()]
                result = {
                    "content": [{"type": "text", "text": json.dumps({"skills": skills}, ensure_ascii=False, indent=2)}]
                }
            elif tool_name == "create_custom_data_skill":
                spec = SkillSpec(
                    skill_id=args["skill_id"],
                    name=args["name"],
                    category="custom",
                    description=args["description"],
                    system_instruction=args.get("system_instruction", ""),
                    builtin=False,
                )
                saved = SkillRegistry().save_custom_skill(spec)
                result = {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps({"saved_skill": saved.model_dump(mode="json")}, ensure_ascii=False, indent=2),
                        }
                    ]
                }
            elif tool_name == "list_available_scrape_jobs":
                settings = get_analyst_settings()
                base = Path(args.get("outputs_dir") or settings.scraper_output_dir).expanduser()
                jobs = []
                if base.exists():
                    for sub in sorted(base.iterdir()):
                        if sub.is_dir() and (sub / "data.json").exists():
                            jobs.append({"job_id": sub.name, "data_json": str((sub / "data.json").resolve())})
                result = {
                    "content": [{"type": "text", "text": json.dumps({"jobs": jobs}, ensure_ascii=False)}]
                }
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


async def _stdio_loop() -> None:
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue
        resp = await handle_mcp_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main() -> None:
    asyncio.run(_stdio_loop())


if __name__ == "__main__":
    main()
