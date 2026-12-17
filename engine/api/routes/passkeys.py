# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""FastAPI routes for W3C WebAuthn Level 2 / FIDO2 Passkeys (zero passwords stored)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response

from engine.api.hooks import passkey_auth as pk
from engine.api.hooks.auth_schema import SESSION_COOKIE_NAME, SESSION_TTL_SECONDS
from engine.api.schemas import (
    PasskeyLoginOptionsRequest,
    PasskeyLoginVerifyRequest,
    PasskeyRegisterOptionsRequest,
    PasskeyRegisterVerifyRequest,
)


def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip().lower()
    return proto == "https"


def _request_host(request: Request) -> str:
    return (request.headers.get("x-forwarded-host") or request.headers.get("host") or "127.0.0.1:8000").split(",")[0].strip()


def _set_session_cookie(response: Response, raw_token: str, *, is_https: bool) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )


def build_router(rt: Any) -> APIRouter:
    router = APIRouter(tags=["passkeys"])

    @router.post("/api/auth/passkeys/register/options")
    def passkey_register_options(
        req: PasskeyRegisterOptionsRequest,
        request: Request,
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Generate WebAuthn registration options for an existing signed-in user OR passwordless signup."""
        current_user = rt._extract_session_user(request, symon_session)
        if current_user is None:
            client_ip = rt._client_ip_from_request(request)
            rt._check_signup_rate_limit(client_ip)
        scheme = "https" if _is_https_request(request) else "http"
        rp_id, expected_origin = pk.resolve_rp_and_origin(scheme=scheme, host=_request_host(request))
        try:
            options = pk.begin_passkey_registration(
                rt.auth_hook,
                current_user=current_user,
                signup_email=req.email,
                rp_id=rp_id,
                expected_origin=expected_origin,
            )
        except pk.PasskeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "options": options}

    @router.post("/api/auth/passkeys/register/verify")
    def passkey_register_verify(
        req: PasskeyRegisterVerifyRequest,
        request: Request,
        response: Response,
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Verify WebAuthn registration, store ONLY public key bytes, and sign in on passwordless signup."""
        current_user = rt._extract_session_user(request, symon_session)
        scheme = "https" if _is_https_request(request) else "http"
        rp_id, expected_origin = pk.resolve_rp_and_origin(scheme=scheme, host=_request_host(request))
        client_ip = rt._client_ip_from_request(request)
        try:
            res = pk.finish_passkey_registration(
                rt.auth_hook,
                credential=req.credential,
                label=req.label,
                rp_id=rp_id,
                expected_origin=expected_origin,
                current_user_id=int(current_user["id"]) if current_user else None,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except pk.PasskeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        user = res["user"]
        if res["created_user"] or user.get("role") == "customer":
            rt.billing_hook.get_wallet(user["id"], user["email"])
        if res["raw_session"]:
            _set_session_cookie(response, res["raw_session"], is_https=_is_https_request(request))
        default_redirect = "/administration/" if user["role"] in ("owner", "admin") else "/symonchat/"
        return {
            "ok": True,
            "passkey": res["passkey"],
            "user": user,
            "created_user": bool(res["created_user"]),
            "redirect": default_redirect,
        }

    @router.post("/api/auth/passkeys/login/options")
    def passkey_login_options(
        req: PasskeyLoginOptionsRequest,
        request: Request,
    ) -> dict[str, Any]:
        """Generate WebAuthn assertion options (supports 1-tap discoverable passkeys)."""
        scheme = "https" if _is_https_request(request) else "http"
        rp_id, expected_origin = pk.resolve_rp_and_origin(scheme=scheme, host=_request_host(request))
        options = pk.begin_passkey_login(
            rt.auth_hook,
            email=req.email,
            rp_id=rp_id,
            expected_origin=expected_origin,
        )
        return {"ok": True, "options": options}

    @router.post("/api/auth/passkeys/login/verify")
    def passkey_login_verify(
        req: PasskeyLoginVerifyRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """Verify WebAuthn ES256/RS256 assertion and issue a 7-day HttpOnly session cookie."""
        scheme = "https" if _is_https_request(request) else "http"
        rp_id, expected_origin = pk.resolve_rp_and_origin(scheme=scheme, host=_request_host(request))
        client_ip = rt._client_ip_from_request(request)
        try:
            raw_token, user = pk.finish_passkey_login(
                rt.auth_hook,
                credential=req.credential,
                rp_id=rp_id,
                expected_origin=expected_origin,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except pk.PasskeyError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        rt._record_login_result(client_ip, user["email"], success=True)
        _set_session_cookie(response, raw_token, is_https=_is_https_request(request))
        default_redirect = "/administration/" if user["role"] in ("owner", "admin") else "/symonchat/"
        return {"ok": True, "user": user, "redirect": default_redirect}

    @router.get("/api/auth/passkeys")
    def passkey_list(user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return {"ok": True, "passkeys": pk.list_user_passkeys(rt.auth_hook, int(user["id"]))}

    @router.delete("/api/auth/passkeys/{passkey_id}")
    def passkey_delete(
        passkey_id: int,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        try:
            deleted = pk.delete_user_passkey(rt.auth_hook, int(user["id"]), int(passkey_id))
        except pk.PasskeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "deleted": deleted}

    return router
