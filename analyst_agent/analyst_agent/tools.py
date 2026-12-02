from __future__ import annotations

from typing import Any, Dict, List

from analyst_agent.config.models import AnalysisRequest, PipelineTaskRequest


def get_analyst_tool_schemas() -> List[Dict[str, Any]]:
    """Return OpenAI/Gemini/MCP-compatible tool definitions for integrating analyst_agent into AI chat hosts."""
    return [
        {
            "type": "function",
            "function": {
                "name": "run_end_to_end_pipeline",
                "description": (
                    "Collect web data or load existing data.json files, prepare records, run analysis skills, "
                    "compare findings with a reference project, and check _meta.source_url citation integrity."
                ),
                "parameters": PipelineTaskRequest.model_json_schema(),
            },
        },
        {
            "type": "function",
            "function": {
                "name": "analyze_scraped_data",
                "description": (
                    "Run multi-skill data processing and grounded analysis on existing scraper_agent data.json outputs."
                ),
                "parameters": AnalysisRequest.model_json_schema(),
            },
        },
    ]
