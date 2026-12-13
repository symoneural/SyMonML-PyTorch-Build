"""Session authorization for Caddy's per-request browser-app preflight."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from routes.app_portal import check_app_grant


def build_router(rt: Any) -> APIRouter:
    router = APIRouter(prefix="/api/apps", tags=["apps"])

    @router.get("/{app_id}/authorize")
    def authorize(app_id: str, request: Request,
                  user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> Response:
        if request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none"):
            raise HTTPException(403, "Same-origin navigation required.")
        # Older browsers may omit Sec-Fetch-Site. If Origin is present it must match.
        origin = request.headers.get("origin")
        host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
        if origin and origin.lower() != "https://" + host.lower():
            raise HTTPException(403, "Invalid origin.")
        app = check_app_grant(rt, user, app_id)
        if app["kind"] != "hosted":
            raise HTTPException(404, "Application unavailable.")
        return Response(status_code=204, headers={
            "X-Symon-Account": str(int(user["id"])), "Cache-Control": "private, no-store", "Vary": "Cookie",
        })

    return router
