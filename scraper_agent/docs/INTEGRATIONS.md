# AI Integration Guides

> **Prerequisites:** Complete the `.venv` and `playwright install chromium` setup in [README.md](../README.md).

> **0-API-Key Mode:** To use your host AI's existing model/subscription (Antigravity, Claude, Codex, Cursor) without configuring a separate API key for `scraper-agent`, leave the key unset (`auto` falls back to `markdown_only`) or pass `extract_mode="markdown_only"`.

| AI Platform | Integration Method | API Key (if using internal LLM) | Guide |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** | Skill + MCP Server | `GEMINI_API_KEY` (or 0-key `markdown_only`) | [antigravity.md](integrations/antigravity.md) |
| **Cursor** | MCP Server + `npx` | OpenAI / Anthropic / Gemini / Ollama / 0-key | [cursor.md](integrations/cursor.md) |
| **Claude Desktop & Claude Code** | MCP Server + Skill | `ANTHROPIC_API_KEY` (or 0-key `markdown_only`) | [claude.md](integrations/claude.md) |
| **OpenAI Codex CLI** | Skill + MCP Server | `OPENAI_API_KEY` (or 0-key `markdown_only`) | [chatgpt.md](integrations/chatgpt.md) |
| **Windsurf, Cline, Zed & Chatbots** | MCP Server + REST/WS | Optional (+ local Ollama / 0-key) | [other-mcp.md](integrations/other-mcp.md) |
