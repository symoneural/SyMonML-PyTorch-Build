"""User-added remote MCP servers: management API, OAuth connect/callback, and the public CIMD document.

Public (no session) endpoints:
  - GET /api/mcp/oauth/client-metadata.json  Client ID Metadata Document; its URL is our OAuth client_id.
  - GET /api/mcp/oauth/callback              OAuth redirect target. Requires the same signed-in SymonStack
                                             user who started the connection (session cookie is SameSite=Lax,
                                             so it is sent on the authorization server's top-level redirect).
Signed-in user endpoints live under /api/chat/custom-mcp/; the admin listing never returns tokens.
"""
from __future__ import annotations

import urllib.parse
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from engine.api.hooks.custom_mcp_oauth import client_metadata_document
from engine.api.hooks.custom_mcp_service import CustomMcpError
from engine.api.schemas import CustomMcpPreviewRequest, CustomMcpServerCreateRequest, CustomMcpServerUpdateRequest

CHAT_RETURN_PATH = "/symonchat/"


def _chat_redirect(**params: str) -> RedirectResponse:
    query = urllib.parse.urlencode({k: v[:160] for k, v in params.items() if v})
    resp = RedirectResponse(f"{CHAT_RETURN_PATH}?{query}", status_code=303)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    def _svc() -> Any:
        return rt.get_custom_mcp_service()

    def _user_errors(fn):  # noqa: ANN001, ANN202
        try:
            return fn()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Custom MCP server not found.") from exc
        except CustomMcpError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/mcp/oauth/client-metadata.json")
    def custom_mcp_client_metadata() -> JSONResponse:
        return JSONResponse(
            client_metadata_document(_svc().base),
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @router.post("/api/chat/custom-mcp/preview")
    def custom_mcp_preview(
        req: CustomMcpPreviewRequest, user: dict[str, Any] = Depends(rt.require_logged_in_user)
    ) -> dict[str, Any]:
        """The '+' on a connector: find it and return the provider's own words as a connect card."""
        return _user_errors(lambda: {"ok": True, **_svc().preview_service(service=req.service, url=req.url)})

    @router.get("/api/chat/custom-mcp/servers")
    def custom_mcp_list(user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return {"ok": True, "servers": _svc().list_servers(int(user["id"]))}

    @router.post("/api/chat/custom-mcp/servers")
    def custom_mcp_add(
        req: CustomMcpServerCreateRequest, user: dict[str, Any] = Depends(rt.require_logged_in_user)
    ) -> dict[str, Any]:
        def _add() -> dict[str, Any]:
            try:
                server = _svc().add_server(
                    int(user["id"]), name=req.name, description=req.description, url=req.url, consent=req.consent
                )
            except ValueError as exc:
                raise CustomMcpError(str(exc)) from exc
            return {"ok": True, "server": server}

        return _user_errors(_add)

    @router.patch("/api/chat/custom-mcp/servers/{server_id}")
    def custom_mcp_update(
        server_id: str, req: CustomMcpServerUpdateRequest, user: dict[str, Any] = Depends(rt.require_logged_in_user)
    ) -> dict[str, Any]:
        return _user_errors(lambda: {"ok": True, "server": _svc().set_enabled(int(user["id"]), server_id, req.enabled)})

    @router.delete("/api/chat/custom-mcp/servers/{server_id}")
    def custom_mcp_remove(server_id: str, user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return _user_errors(lambda: {"ok": _svc().remove_server(int(user["id"]), server_id)})

    @router.post("/api/chat/custom-mcp/servers/{server_id}/oauth/start")
    def custom_mcp_oauth_start(server_id: str, user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return _user_errors(
            lambda: {"ok": True, "authorization_url": _svc().start_connect(int(user["id"]), server_id)}
        )

    @router.post("/api/chat/custom-mcp/servers/{server_id}/disconnect")
    def custom_mcp_disconnect(server_id: str, user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return _user_errors(lambda: {"ok": True, "server": _svc().disconnect(int(user["id"]), server_id)})

    @router.post("/api/chat/custom-mcp/servers/{server_id}/refresh")
    def custom_mcp_refresh(server_id: str, user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return _user_errors(lambda: {"ok": True, "server": _svc().refresh_tools(int(user["id"]), server_id)})

    @router.get("/api/mcp/oauth/callback")
    def custom_mcp_oauth_callback(
        request: Request,
        state: str = "",
        code: str = "",
        iss: str = "",
        error: str = "",
        error_description: str = "",
        symon_session: str | None = Cookie(default=None),
    ) -> RedirectResponse:
        user = rt._extract_session_user(request, symon_session)
        if not user:
            return _chat_redirect(custom_mcp="error", reason="Sign in to SymonStack, then connect the server again.")
        svc = _svc()
        if error:
            if state:
                svc.store.consume_state(state)
            return _chat_redirect(custom_mcp="error", reason=error_description or error)
        if not state or not code:
            return _chat_redirect(custom_mcp="error", reason="The sign-in response was incomplete.")
        try:
            server = svc.finish_connect(int(user["id"]), state=state, code=code, iss=iss or None)
        except (CustomMcpError, KeyError) as exc:
            return _chat_redirect(custom_mcp="error", reason=str(exc).strip("'\""))
        return _chat_redirect(custom_mcp="connected", server=server["name"])

    @router.get("/api/admin/custom-mcp/servers", dependencies=[Depends(rt.require_logged_in_admin)])
    def admin_custom_mcp_servers() -> dict[str, Any]:
        servers = _svc().store.list_all_servers()
        return {
            "ok": True,
            "servers": [
                {
                    k: s[k]
                    for k in ("id", "user_id", "name", "url", "auth_mode", "enabled", "connected", "last_error", "created_at")
                }
                | {"tools_count": len(s["tools"])}
                for s in servers
            ],
        }

    return router
