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
                    "Master Task Manager Agent: takes target URL(s) and/or existing data.json paths, "
                    "runs web scraping, 0-token buffer refinery, multi-skill data analysis (12+ skills), "
                    "Reference Project gap comparison, and independent _meta.source_url citation verification."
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
