"""Dispatch account-backed requests without falling back to an API provider."""
from agent_ai import codex


async def complete_json(model, messages, timeout_s=180):
    if model.startswith("antigravity/"):
        from agent_ai import gemini
        return await gemini.complete_json(model, messages, timeout_s=timeout_s)
    return await codex.complete_json(model, messages, timeout_s=timeout_s)
