"""Session authorization for Caddy's per-request browser-app preflight."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from engine.api.hooks.app_hosts import is_hosted
from engine.api.hooks.auth_hook import SESSION_COOKIE_NAME


def build_router(rt: Any) -> APIRouter:
    router = APIRouter(prefix="/api/apps", tags=["apps"])

    @router.get("/{app_id}/authorize")
    def authorize(app_id: str, request: Request) -> Response:
        if request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
            raise HTTPException(403, "Same-origin navigation required.")
        # Older browsers may omit Sec-Fetch-Site. If Origin is present it must match.
        origin = request.headers.get("origin")
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host", "")).strip()
        proto = (request.headers.get("x-forwarded-proto") or "").strip().lower()
        host_only = host.split(":")[0].lower()
        allowed_origins = {"https://" + host.lower()}
        if host_only in ("127.0.0.1", "localhost") and proto != "https":
            allowed_origins.add("http://" + host.lower())
        if origin and origin.lower() not in allowed_origins:
            raise HTTPException(403, "Invalid origin.")
        if request.headers.get("x-forwarded-method", "GET") not in ("GET", "HEAD") and not origin:
            raise HTTPException(403, "Origin required.")
        logged_in, account = rt.auth_hook.gateway_account(
            request.cookies.get(SESSION_COOKIE_NAME), f"/apps/{app_id}"
        )
        private = {"Cache-Control": "private, no-store", "Vary": "Cookie"}
        if not logged_in:
            raise HTTPException(401, "Login required.", headers=private)
        if not account or not is_hosted(app_id):
            raise HTTPException(404, "Application unavailable.", headers=private)
        return Response(status_code=204, headers={
            "X-Symon-Account": str(account), **private,
        })

    return router
