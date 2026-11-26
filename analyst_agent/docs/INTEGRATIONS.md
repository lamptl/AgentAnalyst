# AI Integration Guides (`analyst-agent`)

> **Prerequisites:** Ensure the virtual environment is set up (see [README.md](../README.md)). The CLI binary `analyst-agent` and MCP binary `analyst-agent-mcp` are installed in `.venv/bin/`.

> **0-API-Key Mode:** To use your host AI's existing model/subscription (Antigravity, Claude, Codex, Cursor) without configuring a separate API key for `analyst-agent`, leave the key unset (`auto` automatically switches to `deterministic_only`) or pass `mode="deterministic_only"`. All **12+ Data Processing Skills** (`chart_power`, `slide_deck_builder`, `ui_ux_designer`, `data_bug_doctor`, `forecast_prediction`, `project_improver`, etc.) still execute deterministically and generate interactive HTML/JSON deliverables at 0 token cost!

| AI Platform | Integration Method | API Key (if using internal LLM) | Guide |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** | Skill + MCP Server + CLI | `GEMINI_API_KEY` (or 0-key `deterministic_only`) | [antigravity.md](integrations/antigravity.md) |
| **Cursor** | MCP Server + `npx` + CLI | OpenAI / Anthropic / Gemini / Ollama / 0-key | [cursor.md](integrations/cursor.md) |
| **Claude Desktop & Claude Code** | MCP Server + Skill + CLI | `ANTHROPIC_API_KEY` (or 0-key `deterministic_only`) | [claude.md](integrations/claude.md) |
| **OpenAI Codex CLI** | Skill + MCP Server + CLI | `OPENAI_API_KEY` (or 0-key `deterministic_only`) | [chatgpt.md](integrations/chatgpt.md) |
| **Windsurf, Cline, Zed & Chatbots** | MCP Server + REST/WS + CLI | Optional (+ local Ollama / 0-key) | [other-mcp.md](integrations/other-mcp.md) |
