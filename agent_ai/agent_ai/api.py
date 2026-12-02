"""Local host account controls, mounted behind each workbench's auth middleware."""
from __future__ import annotations

import ipaddress
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from agent_ai.codex import AIConnectionError, CodexAccount, find_codex
from agent_ai.gemini import GeminiAccount, find_gemini
from agent_ai.config import ConnectionPreference, read_preference, save_preference
from agent_ai.normalization import NormalizationRequest, normalize_prompts


def is_local(request: Optional[Request]) -> bool:
    try:
        return bool(request and request.client and ipaddress.ip_address(request.client.host).is_loopback)
    except ValueError:
        return False


def require_local(request: Request) -> None:
    if not is_local(request):
        raise HTTPException(403, "Host AI accounts are available only from the local workbench.")


class PrimarySelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["codex", "gemini", "legacy", "none"]
    model: Optional[str] = Field(default=None, max_length=160, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]*$")


class AccountSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["codex", "gemini"] = "codex"


def create_ai_router(account: CodexAccount, gemini_account: Optional[GeminiAccount] = None,
                     settings_provider=None) -> APIRouter:
    router = APIRouter(prefix="/api/ai")
    accounts = {"codex": account, "gemini": gemini_account or GeminiAccount()}
    labels = {"codex": "Codex", "gemini": "Gemini"}
    finders = {"codex": find_codex, "gemini": find_gemini}

    @router.post("/normalize", dependencies=[Depends(require_local)])
    async def normalize(payload: NormalizationRequest):
        try:
            return await normalize_prompts(payload, settings_provider() if settings_provider else None)
        except AIConnectionError as exc:
            raise HTTPException(503, str(exc)) from None
        except (ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(502, "AI returned an invalid normalization. Your original request is unchanged. Retry or turn off normalization.") from None
        except Exception:
            raise HTTPException(503, "AI normalization failed. Check the selected connection and retry, or turn off normalization.") from None

    @router.get("/connection", dependencies=[Depends(require_local)])
    async def connection(provider: Optional[Literal["codex", "gemini"]] = None):
        preference = read_preference()
        provider = provider or (preference.provider if preference.provider in accounts else "codex")
        account = accounts[provider]
        label = labels[provider]
        response = {"primary": preference.model_dump(), "installed": bool(finders[provider]()),
                    "connected": False, "models": [], "pending": False, "login_url": None,
                    "error": None, "provider": provider, "plan": None}
        if not response["installed"]:
            runtime = "Antigravity" if provider == "gemini" else label
            response["error"] = f"{runtime} CLI was not found. Install the {runtime} runtime on the host, then refresh."
            return response
        # A fresh reader observes sign-in changes made by the other workbench or
        # CLI. Keep the login owner alive only while its browser callback runs.
        reader = account if account.login_id else type(account)()
        try:
            response.update(await reader.account())
            if response["connected"]:
                response["models"] = await reader.models()
            response.update(pending=bool(account.login_id), login_url=account.login_url, error=account.login_error)
        except AIConnectionError as exc:
            response["error"] = str(exc)
        except OSError:
            response["error"] = f"{label} could not start. Check the {label} installation on this host."
        finally:
            if reader is not account:
                await reader.close()
        return response

    @router.post("/login", dependencies=[Depends(require_local)])
    async def login(selection: Optional[AccountSelection] = None):
        provider = selection.provider if selection else "codex"
        try:
            return await accounts[provider].login()
        except AIConnectionError as exc:
            raise HTTPException(503, str(exc)) from None
        except OSError:
            raise HTTPException(503, f"{labels[provider]} could not start. Check the installation on this host.") from None

    @router.post("/login/cancel", dependencies=[Depends(require_local)])
    async def cancel(selection: Optional[AccountSelection] = None):
        selected = accounts[selection.provider if selection else "codex"]
        try:
            await selected.cancel_login()
            return {"cancelled": True}
        except AIConnectionError as exc:
            raise HTTPException(503, str(exc)) from None

    @router.post("/primary", dependencies=[Depends(require_local)])
    async def primary(selection: PrimarySelection):
        if selection.provider not in accounts and selection.model is not None:
            raise HTTPException(422, "Only an account connection accepts a model selection here.")
        if selection.provider in accounts:
            account = accounts[selection.provider]
            label = labels[selection.provider]
            if account.login_id:
                raise HTTPException(409, "Complete or cancel the pending sign-in before selecting the primary AI.")
            reader = type(account)()
            try:
                if not (await reader.account())["connected"]:
                    raise HTTPException(409, f"Sign in before selecting {label} as the primary AI.")
                models = await reader.models()
                if not models:
                    raise HTTPException(409, f"No {label} models are available for this account.")
                if selection.model and selection.model not in {model["id"] for model in models}:
                    raise HTTPException(422, "Select an available model or refresh the model list.")
            except AIConnectionError as exc:
                raise HTTPException(503, str(exc)) from None
            except OSError:
                raise HTTPException(503, f"{label} could not start. Check the installation on this host.") from None
            finally:
                await reader.close()
        try:
            save_preference(ConnectionPreference(provider=selection.provider, model=selection.model))
        except OSError:
            raise HTTPException(503, "Could not save AI preferences. Check the shared configuration directory permissions.") from None
        return {"primary": read_preference().model_dump(), "saved": True}

    @router.get("/assets/{name}")
    async def asset(name: str):
        if name not in {"connection.js", "connection.css", "normalization.js", "normalization.css",
                        "workbench.js", "workbench.css", "i18n.js", "report.js", "utilities.css"}:
            raise HTTPException(404)
        return FileResponse(Path(__file__).parent / "web" / name,
                            media_type="application/javascript" if name.endswith(".js") else "text/css")

    return router
