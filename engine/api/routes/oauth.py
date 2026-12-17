# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""FastAPI routes for GitHub OAuth 2.0 sign-in, account linking, and native app exchange."""
from __future__ import annotations

import secrets
import urllib.parse
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse

from engine.api.hooks import github_oauth as gh
from engine.api.hooks.auth_schema import (
    OAUTH_NONCE_COOKIE_NAME,
    OAUTH_STATE_TTL_SECONDS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
)
from engine.api.schemas import OAuthExchangeRequest


def _is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip().lower()
    return proto == "https"


def _request_host(request: Request) -> str:
    return (request.headers.get("x-forwarded-host") or request.headers.get("host") or "127.0.0.1:8000").split(",")[0].strip()


def _error_redirect(next_path: str, message: str, *, mobile_redirect_uri: str = "") -> RedirectResponse:
    safe_msg = (message or "GitHub sign-in failed.").strip()[:220]
    if mobile_redirect_uri:
        sep = "&" if "?" in mobile_redirect_uri else "?"
        url = f"{mobile_redirect_uri}{sep}{urllib.parse.urlencode({'error': safe_msg})}"
        resp = RedirectResponse(url, status_code=302)
        resp.headers["Cache-Control"] = "no-store"
        return resp
    target_base = "/administration/" if next_path.startswith("/administration") else "/symonchat/"
    query = urllib.parse.urlencode({"auth": "signin", "oauth_error": safe_msg})
    resp = RedirectResponse(f"{target_base}?{query}", status_code=303)
    resp.headers["Cache-Control"] = "no-store"
    return resp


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
    router = APIRouter(tags=["oauth"])

    @router.get("/api/auth/oauth/providers")
    def oauth_providers() -> dict[str, Any]:
        return {"ok": True, "providers": gh.public_oauth_providers()}

    @router.get("/api/auth/github/start")
    @router.get("/api/auth/oauth/github/start")
    def github_oauth_start(
        request: Request,
        next: str = Query(default="/symonchat/"),
        mode: str = Query(default="signin"),
        mobile_redirect: str = Query(default=""),
        symon_session: str | None = Cookie(default=None),
    ) -> RedirectResponse:
        next_path = gh.safe_next_path(next, default="/symonchat/")
        try:
            mobile_uri = gh.safe_mobile_redirect_uri(mobile_redirect)
        except gh.OAuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cfg = gh.load_github_oauth_config()
        if not cfg.enabled:
            if "application/json" in (request.headers.get("accept") or "").lower():
                raise HTTPException(
                    status_code=503,
                    detail="GitHub sign-in is not configured on this server yet.",
                )
            return _error_redirect(
                next_path,
                "GitHub sign-in is not configured yet. Ask the host administrator to set SYMON_GITHUB_OAUTH_CLIENT_ID and SYMON_GITHUB_OAUTH_CLIENT_SECRET.",
                mobile_redirect_uri=mobile_uri,
            )

        link_user_id: int | None = None
        if (mode or "").strip().lower() == "link":
            current_user = rt._extract_session_user(request, symon_session)
            if not current_user:
                return _error_redirect(next_path, "Sign in first before linking GitHub.", mobile_redirect_uri=mobile_uri)
            link_user_id = int(current_user["id"])

        nonce = secrets.token_urlsafe(32)
        state = gh.create_oauth_state(
            rt.auth_hook,
            provider=gh.GITHUB_PROVIDER,
            next_path=next_path,
            nonce=nonce,
            link_user_id=link_user_id,
            mobile_redirect_uri=mobile_uri,
        )
        redirect_uri = gh.resolve_redirect_uri(
            cfg,
            scheme="https" if _is_https_request(request) else "http",
            host=_request_host(request),
        )
        authorize_url = gh.build_github_authorize_url(
            client_id=cfg.client_id,
            redirect_uri=redirect_uri,
            state=state,
        )
        resp = RedirectResponse(authorize_url, status_code=302)
        resp.headers["Cache-Control"] = "no-store"
        resp.set_cookie(
            key=OAUTH_NONCE_COOKIE_NAME,
            value=nonce,
            max_age=OAUTH_STATE_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
            path="/api/auth/",
        )
        return resp

    @router.get("/api/auth/github/callback")
    @router.get("/api/auth/oauth/github/callback")
    def github_oauth_callback(
        request: Request,
        code: str = Query(default=""),
        state: str = Query(default=""),
        error: str = Query(default=""),
        error_description: str = Query(default=""),
        symon_oauth_nonce: str | None = Cookie(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> RedirectResponse:
        next_path = "/symonchat/"
        mobile_uri = ""
        cfg = gh.load_github_oauth_config()

        def _finish_error(msg: str) -> RedirectResponse:
            resp = _error_redirect(next_path, msg, mobile_redirect_uri=mobile_uri)
            resp.delete_cookie(key=OAUTH_NONCE_COOKIE_NAME, path="/api/auth/")
            return resp

        if error:
            if state and symon_oauth_nonce:
                try:
                    st = gh.consume_oauth_state(
                        rt.auth_hook,
                        raw_state=state,
                        provider=gh.GITHUB_PROVIDER,
                        nonce=symon_oauth_nonce,
                    )
                    next_path = st["next_path"]
                    mobile_uri = st["mobile_redirect_uri"]
                except gh.OAuthError:
                    pass
            return _finish_error(error_description or f"GitHub sign-in cancelled ({error}).")

        if not cfg.enabled:
            return _finish_error("GitHub sign-in is not configured on this server.")
        if not code.strip():
            return _finish_error("GitHub did not return an authorization code.")

        try:
            st = gh.consume_oauth_state(
                rt.auth_hook,
                raw_state=state,
                provider=gh.GITHUB_PROVIDER,
                nonce=symon_oauth_nonce,
            )
            next_path = st["next_path"]
            mobile_uri = st["mobile_redirect_uri"]
            link_user_id = st["link_user_id"]
            if link_user_id is not None:
                current_user = rt._extract_session_user(request, symon_session)
                if not current_user or int(current_user["id"]) != int(link_user_id):
                    return _finish_error("Your session changed while linking GitHub. Try again.")

            redirect_uri = gh.resolve_redirect_uri(
                cfg,
                scheme="https" if _is_https_request(request) else "http",
                host=_request_host(request),
            )
            access_token = gh.exchange_github_code(
                client_id=cfg.client_id,
                client_secret=cfg.client_secret,
                code=code.strip(),
                redirect_uri=redirect_uri,
            )
            identity = gh.fetch_github_identity(access_token)
            client_ip = rt._client_ip_from_request(request)
            raw_token, user, created = gh.resolve_or_provision_oauth_user(
                rt.auth_hook,
                provider=gh.GITHUB_PROVIDER,
                provider_user_id=identity["provider_user_id"],
                provider_login=identity["login"],
                verified_emails=identity["verified_emails"],
                owner_logins=cfg.owner_logins,
                link_user_id=link_user_id,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except gh.OAuthError as exc:
            return _finish_error(str(exc))

        # Ensure wallet exists for customer accounts and clear any stale password lockout for this user/IP.
        if created or user.get("role") == "customer":
            rt.billing_hook.get_wallet(user["id"], user["email"])
        rt._record_login_result(rt._client_ip_from_request(request), user["email"], success=True)

        if mobile_uri:
            # Native Apple app handoff via ASWebAuthenticationSession: single-use 120s code.
            rt.auth_hook.revoke_session_token(raw_token)
            exchange_code = gh.create_oauth_exchange_code(rt.auth_hook, int(user["id"]))
            sep = "&" if "?" in mobile_uri else "?"
            target = f"{mobile_uri}{sep}{urllib.parse.urlencode({'code': exchange_code})}"
            resp = RedirectResponse(target, status_code=302)
            resp.headers["Cache-Control"] = "no-store"
            resp.delete_cookie(key=OAUTH_NONCE_COOKIE_NAME, path="/api/auth/")
            return resp

        destination = next_path
        if user.get("role") in ("owner", "admin") and destination == "/administration":
            destination = "/administration/"
        elif user.get("role") not in ("owner", "admin") and destination.startswith("/administration"):
            destination = "/symonchat/"

        resp = RedirectResponse(destination, status_code=303)
        resp.headers["Cache-Control"] = "no-store"
        resp.delete_cookie(key=OAUTH_NONCE_COOKIE_NAME, path="/api/auth/oauth/")
        _set_session_cookie(resp, raw_token, is_https=_is_https_request(request))
        return resp

    @router.post("/api/auth/oauth/exchange")
    def oauth_exchange(req: OAuthExchangeRequest, request: Request, response: Response) -> dict[str, Any]:
        """Exchange a single-use 120-second native OAuth code for a real 7-day session cookie."""
        client_ip = rt._client_ip_from_request(request)
        try:
            raw_token, user = gh.consume_oauth_exchange_code(
                rt.auth_hook,
                req.code,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except gh.OAuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        rt._record_login_result(client_ip, user["email"], success=True)
        _set_session_cookie(response, raw_token, is_https=_is_https_request(request))
        default_redirect = "/administration/" if user["role"] in ("owner", "admin") else "/symonchat/"
        return {"ok": True, "user": user, "redirect": default_redirect}

    @router.get("/api/auth/oauth/identities")
    def oauth_identities(user: dict[str, Any] = Depends(rt.require_logged_in_user)) -> dict[str, Any]:
        return {
            "ok": True,
            "identities": gh.list_user_oauth_identities(rt.auth_hook, int(user["id"])),
        }

    @router.delete("/api/auth/oauth/identities/{provider}")
    def oauth_unlink(
        provider: str,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        try:
            unlinked = gh.unlink_user_oauth_identity(rt.auth_hook, int(user["id"]), provider)
            return {"ok": True, "unlinked": unlinked}
        except gh.OAuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return router
