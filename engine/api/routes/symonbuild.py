# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
# SyMoNsAyLeaRn — SyMoNeuRaL, a subdivision of SymonSaysLLC.
"""FastAPI HTTP router (`/api/symonbuild/*`) and standalone app factory for SymonBuild.

Exposes all seven read-only build-capability routes:
  GET /api/symonbuild/health
  GET /api/symonbuild/bitbakes
  GET /api/symonbuild/devtools
  GET /api/symonbuild/configs
  GET /api/symonbuild/layers
  GET /api/symonbuild/cooker-live
  GET /api/symonbuild/buildable

Mounted inside `engine.api.app` (via `engine/api/routes/apps.py`) with owner/admin +
optional `SYM_BUILD_TOKEN` access control, and also runnable standalone via
`scripts/symonbuild.py serve` preserving the original loopback/off-loopback token contract.
"""
from __future__ import annotations

import hmac
import ipaddress
import os
import time
from typing import Annotated, Any, Callable

from fastapi import APIRouter, Cookie, Depends, FastAPI, Header, HTTPException, Request, status

from engine.api.hooks.auth_hook import SESSION_COOKIE_NAME
from engine.app.symonbuild import cooker as C

UNIT = "symonbuild"
STARTED = time.time()


def _open_on_loopback() -> bool:
    """Loopback binds need no extra token in standalone mode; off-loopback binds require one."""
    host = (os.environ.get("SYM_BUILD_HOST") or "127.0.0.1").strip()
    if host.lower() in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _matches_build_token(authorization: str | None) -> bool:
    expected = (os.environ.get("SYM_BUILD_TOKEN") or "").strip()
    if not expected or not authorization or not authorization.startswith("Bearer "):
        return False
    got = authorization.removeprefix("Bearer ").strip()
    return hmac.compare_digest(got, expected)


def require_standalone_token(authorization: Annotated[str | None, Header()] = None) -> None:
    """Standalone service auth: open on loopback bind; requires SYM_BUILD_TOKEN off-loopback."""
    if _open_on_loopback():
        return
    expected = (os.environ.get("SYM_BUILD_TOKEN") or "").strip()
    if not expected:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="symonbuild is unconfigured: SYM_BUILD_TOKEN is not set",
        )
    got = (authorization or "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(got, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="bad token")


def _guard(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except C.BuildError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(e))


def _register_routes(router: APIRouter, auth_dep: Callable[..., Any]) -> None:
    @router.get("/health")
    def health() -> dict[str, Any]:
        """Public; answers before the unit is configured and before anything is buildable."""
        return {
            "unit": UNIT,
            "status": "ok",
            "uptime_s": round(time.time() - STARTED, 1),
            "configured": bool((os.environ.get("SYM_BUILD_TOKEN") or "").strip()),
        }

    @router.get("/bitbakes", dependencies=[Depends(auth_dep)])
    def bitbakes() -> dict[str, Any]:
        """Every task executor found, its version read from the file, and the version spread."""
        return _guard(C.bitbakes)

    @router.get("/devtools", dependencies=[Depends(auth_dep)])
    def devtools() -> dict[str, Any]:
        """The OE tooling beside the executor. An absent tool is named, never omitted."""
        return _guard(C.devtools)

    @router.get("/configs", dependencies=[Depends(auth_dep)])
    def configs() -> dict[str, Any]:
        """Every build configuration, and for each declared layer whether it exists on disk."""
        return _guard(C.configs)

    @router.get("/layers", dependencies=[Depends(auth_dep)])
    def layers() -> dict[str, Any]:
        """Layers on disk, the name each declares, and whether it is acquired or merely present."""
        return _guard(C.layers)

    @router.get("/cooker-live", dependencies=[Depends(auth_dep)])
    def cooker_live() -> dict[str, Any]:
        """Is a cooker running? Read from the process table every time. R2 rests on this."""
        return _guard(C.cooker_live)

    @router.get("/buildable", dependencies=[Depends(auth_dep)])
    def buildable() -> dict[str, Any]:
        """Could a build run right now — per precondition, with what is in the way when it cannot."""
        return _guard(C.buildable)


def build_router(rt: Any) -> APIRouter:
    """Mounted SymonStack router (prefix `/api/symonbuild` supplied by `apps.py`).

    Accepts a valid `SYM_BUILD_TOKEN` Bearer header when configured, or delegates directly
    to SymonStack's owner/admin auth guard (`rt.require_admin_auth`) so remote internet traffic
    never inspects host paths or `/proc` without owner/admin credentials.
    """

    def _require_mounted_auth(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    ) -> None:
        if _matches_build_token(authorization):
            return
        rt.require_admin_auth(request, authorization=authorization, symon_session=symon_session)

    router = APIRouter(tags=["symonbuild"])
    _register_routes(router, _require_mounted_auth)
    return router


def create_standalone_app() -> FastAPI:
    """Standalone FastAPI app preserving `SymonSayDistribute@symonbuild` `service.py` semantics."""
    standalone = FastAPI(
        title="SyMoNeuRaL symonbuild",
        version="1.0.0",
        description="The build capability, reported. Never exercised.",
        docs_url="/api/symonbuild/docs",
        openapi_url="/api/symonbuild/openapi.json",
    )
    router = APIRouter(prefix="/api/symonbuild", tags=["symonbuild"])
    _register_routes(router, require_standalone_token)
    standalone.include_router(router)
    return standalone
