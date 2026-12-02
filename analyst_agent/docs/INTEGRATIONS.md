# AI Integration Guides (`analyst-agent`)

> **Prerequisites:** Ensure the virtual environment is set up (see [README.md](../README.md)). The CLI binary `analyst-agent` and MCP binary `analyst-agent-mcp` are installed in `.venv/bin/`.

> **Without an API key:** Leave provider credentials unset to let `auto` select `deterministic_only`, or pass `mode="deterministic_only"` explicitly. Built-in skills produce reports and HTML/JSON artifacts without LLM calls. The `forecast_prediction` skill requires an explicit `scenario_metric` and reports descriptive quartiles. Your host AI can interpret the returned data using its existing model.

| AI Platform | Integration Method | API Key (if using internal LLM) | Guide |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** | Skill + MCP Server + CLI | `GEMINI_API_KEY` (or 0-key `deterministic_only`) | [antigravity.md](integrations/antigravity.md) |
| **Cursor** | MCP Server + `npx` + CLI | OpenAI / Anthropic / Gemini / Ollama / 0-key | [cursor.md](integrations/cursor.md) |
| **Claude Desktop & Claude Code** | MCP Server + Skill + CLI | `ANTHROPIC_API_KEY` (or 0-key `deterministic_only`) | [claude.md](integrations/claude.md) |
| **OpenAI Codex CLI** | Skill + MCP Server + CLI | `OPENAI_API_KEY` (or 0-key `deterministic_only`) | [chatgpt.md](integrations/chatgpt.md) |
| **Windsurf, Cline, Zed & Chatbots** | MCP Server + REST/WS + CLI | Optional (+ local Ollama / 0-key) | [other-mcp.md](integrations/other-mcp.md) |
