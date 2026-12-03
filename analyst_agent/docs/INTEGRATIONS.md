# AI Integration Guides (`analyst-agent`)

> **Prerequisites:** Ensure the shared workspace virtual environment is set up (see root [README.md](../../README.md)). The CLI binary `analyst-agent` and MCP binary `analyst-agent-mcp` are installed in `scraper_agent/.venv/bin/` (or your active `.venv/bin/`).

> **Without an API key:** You have two 0-API-Key options:
> 1. **Account-backed AI (Codex / ChatGPT or Gemini / Google via Antigravity CLI):** Connect once in **AI Connection** in the web workbench (see [agent_ai/README.md](../../agent_ai/README.md)); the saved connection is shared automatically by CLI and MCP runs.
> 2. **Deterministic mode (`deterministic_only`):** Leave provider credentials unset (or pass `mode="deterministic_only"`). Built-in skills run 0-token data profiling, reports, and HTML/JSON artifacts so your host AI can interpret the structured output with its own model. The `forecast_prediction` skill reports descriptive quartiles and requires an explicit `scenario_metric`.

| AI Platform | Integration Method | API Key (if using internal LLM) | Guide |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** | Skill + MCP Server + CLI | `GEMINI_API_KEY` (or 0-key `deterministic_only`) | [antigravity.md](integrations/antigravity.md) |
| **Cursor** | MCP Server + `npx` + CLI | OpenAI / Anthropic / Gemini / Ollama / 0-key | [cursor.md](integrations/cursor.md) |
| **Claude Desktop & Claude Code** | MCP Server + Skill + CLI | `ANTHROPIC_API_KEY` (or 0-key `deterministic_only`) | [claude.md](integrations/claude.md) |
| **OpenAI Codex CLI** | Skill + MCP Server + CLI | `OPENAI_API_KEY` (or 0-key `deterministic_only`) | [chatgpt.md](integrations/chatgpt.md) |
| **Windsurf, Cline, Zed & Chatbots** | MCP Server + REST/WS + CLI | Optional (+ local Ollama / 0-key) | [other-mcp.md](integrations/other-mcp.md) |
