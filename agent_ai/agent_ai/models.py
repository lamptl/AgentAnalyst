"""Non-blocking model discovery for the two settings classes."""
from typing import List

from agent_ai.codex import AIConnectionError, CodexAccount
from agent_ai.config import primary_model


async def available_account_models() -> List[str]:
    default = primary_model()
    if not default:
        return []
    if default.startswith("antigravity/"):
        from agent_ai.gemini import GeminiAccount
        account = GeminiAccount()
        prefix = "antigravity/"
    else:
        account = CodexAccount()
        prefix = "codex/"
    try:
        if (await account.account())["connected"]:
            models = [prefix + row["id"] for row in await account.models()]
            return list(dict.fromkeys([default, prefix + "auto", *models]))
    except (AIConnectionError, OSError):
        pass
    finally:
        await account.close()
    # Keep the configured route visible; never silently choose an API provider.
    return list(dict.fromkeys([default, prefix + "auto"]))
