"""Session-bound Symon Portal catalog and launch API.

Only registered browser apps with an exact, private account grant are eligible.
Database route targets are never destinations or proxy configuration.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from engine.app.first_party_registry import list_first_party_apps
from engine.api.hooks.app_hosts import launch_remote, remote_apps
from engine.api.hooks.auth_schema import INITIAL_ROUTES
from shared.app_ids import APP_ID, LOCAL_IDS


_PRIVATE = {"Cache-Control": "private, no-store", "Vary": "Cookie"}
_CHAT_NAME = next(name for slug, name, *_ in INITIAL_ROUTES if slug == "/symonchat")
_LOCAL_PATHS = {
    "symonchat": "/symonchat/",
    **{app["app_id"]: app["standalone_route"] for app in list_first_party_apps()
       if app["app_id"] == "ravencalc"},
}


_PUBLIC_APP_FIELDS = (
    "id",
    "name",
    "title",
    "description",
    "kind",
    "path",
    "capabilities",
    "readiness",
    "access_policy",
)


def _symonchat_readiness(rt: Any, user: dict[str, Any]) -> str:
    if user.get("role") in ("owner", "admin"):
        return "ready"
    checker = getattr(rt, "_customer_chat_enabled", None)
    if callable(checker):
        try:
            return "ready" if bool(checker()) else "unavailable"
        except Exception:
            return "ready"
    return "ready"


def _catalog(rt: Any, user: dict[str, Any]) -> list[dict[str, Any]]:
    if not user or not user.get("session_id"):
        raise HTTPException(401, "Login required.", headers=_PRIVATE)
    private = rt.auth_hook.account_app_grants(user["id"], user["session_id"])
    apps: list[dict[str, Any]] = []
    if "/symonchat" in private:
        apps.append({
            "id": "symonchat",
            "name": _CHAT_NAME,
            "title": _CHAT_NAME,
            "kind": "web",
            "path": "/symonchat/",
            "description": "Chat with Symon and revisit your conversations.",
            "capabilities": ["chat", "code", "sigils", "image", "mcp", "inline-apps"],
            "readiness": _symonchat_readiness(rt, user),
            "access_policy": "per_account_grant",
        })
    for spec in list_first_party_apps():
        app_id = spec["app_id"]
        if app_id in _LOCAL_PATHS:
            grant_slugs = {_LOCAL_PATHS[app_id].rstrip("/"), f"/{app_id}"}
            if not (grant_slugs & private):
                continue
            caps = list(spec.get("capabilities") or ["algebra", "calculus", "steps", "graphing"])
            apps.append({
                "id": app_id,
                "name": spec["name"],
                "title": spec["name"],
                "kind": "web",
                "path": _LOCAL_PATHS[app_id],
                "description": spec["tagline"],
                "capabilities": caps,
                "readiness": "ready",
                "access_policy": "per_account_grant",
            })
    for host in remote_apps():
        app_id = str(host["id"])
        if app_id in LOCAL_IDS or not APP_ID.fullmatch(app_id):
            continue
        if f"/apps/{app_id}" in private:
            apps.append({k: host[k] for k in _PUBLIC_APP_FIELDS})
    return apps


def check_app_grant(rt: Any, user: dict[str, Any], app_id: str) -> dict[str, str]:
    """Reuse on every launch and gateway request, including asset requests."""
    for app in _catalog(rt, user):
        if app["id"] == app_id:
            return app
    # Keep nonexistent, disabled, and unassigned application IDs indistinguishable.
    raise HTTPException(404, "Application unavailable.", headers=_PRIVATE)


def build_router(rt: Any) -> APIRouter:
    router = APIRouter(prefix="/api/apps", tags=["apps"])

    @router.get("/catalog")
    def catalog(response: Response, user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        response.headers.update(_PRIVATE)
        return {"schema": "symon.apps.v1", "account": {"email": user["email"]}, "apps": _catalog(rt, user)}

    @router.post("/{app_id}/launch")
    def launch(app_id: str, request: Request, response: Response,
               user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        response.headers.update(_PRIVATE)
        # A bearer header must never opt a cookie-based launch out of origin checks.
        if request.headers.get("authorization") or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            raise HTTPException(403, "Same-origin session required.", headers=_PRIVATE)
        check_app_grant(rt, user, app_id)
        if app_id in _LOCAL_PATHS:
            return {"url": _LOCAL_PATHS[app_id]}
        return launch_remote(app_id, user)

    return router
