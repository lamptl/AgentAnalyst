# AI Integration Guides

> **Prerequisites:** Complete the `scraper_agent/.venv` and `playwright install chromium` setup in [README.md](../README.md) (or root [README.md](../../README.md)).

> **Without an API key:** You have two 0-API-Key options:
> 1. **Account-backed AI (Codex / ChatGPT or Gemini / Google via Antigravity CLI):** Connect once in **AI Connection** in the web workbench (see [agent_ai/README.md](../../agent_ai/README.md)); CLI and MCP runs reuse that connection automatically.
> 2. **Host-AI / Deterministic mode (`markdown_only` or `css`):** Leave provider credentials unset (`auto` falls back to `markdown_only`) or pass `extract_mode="markdown_only"` so your host AI (Antigravity, Claude, Codex, Cursor) parses the returned Markdown using its own subscription.

| AI Platform | Integration Method | API Key (if using internal LLM) | Guide |
| :--- | :--- | :--- | :--- |
| **Google Antigravity** | Skill + MCP Server | `GEMINI_API_KEY` (or 0-key `markdown_only`) | [antigravity.md](integrations/antigravity.md) |
| **Cursor** | MCP Server + `npx` | OpenAI / Anthropic / Gemini / Ollama / 0-key | [cursor.md](integrations/cursor.md) |
| **Claude Desktop & Claude Code** | MCP Server + Skill | `ANTHROPIC_API_KEY` (or 0-key `markdown_only`) | [claude.md](integrations/claude.md) |
| **OpenAI Codex CLI** | Skill + MCP Server | `OPENAI_API_KEY` (or 0-key `markdown_only`) | [chatgpt.md](integrations/chatgpt.md) |
| **Windsurf, Cline, Zed & Chatbots** | MCP Server + REST/WS | Optional (+ local Ollama / 0-key) | [other-mcp.md](integrations/other-mcp.md) |
