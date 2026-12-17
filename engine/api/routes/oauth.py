# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""FastAPI routes for GitHub OAuth 2.0 sign-in, account linking, and native app exchange."""
from __future__ import annotations

import secrets
import urllib.parse
from typing import Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse

from engine.api.hooks import email_hook, github_oauth as gh, google_oauth as gauth
from engine.api.hooks.auth_schema import (
    OAUTH_NONCE_COOKIE_NAME,
    OAUTH_STATE_TTL_SECONDS,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
)
from engine.api.hooks.runtime_env_store import runtime_keyring_status, save_runtime_env_file
from engine.api.schemas import (
    GitHubOAuthConfigUpdateRequest,
    GoogleOAuthConfigUpdateRequest,
    MailConfigUpdateRequest,
    MailTestRequest,
    OAuthExchangeRequest,
)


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
        code_verifier, code_challenge = gauth.generate_pkce_pair()
        state = gh.create_oauth_state(
            rt.auth_hook,
            provider=gh.GITHUB_PROVIDER,
            next_path=next_path,
            nonce=nonce,
            link_user_id=link_user_id,
            mobile_redirect_uri=mobile_uri,
            code_verifier=code_verifier,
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
            code_challenge=code_challenge,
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
                code_verifier=st.get("code_verifier", ""),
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
        resp.delete_cookie(key=OAUTH_NONCE_COOKIE_NAME, path="/api/auth/")
        _set_session_cookie(resp, raw_token, is_https=_is_https_request(request))
        return resp

    @router.get("/api/auth/google/start")
    @router.get("/api/auth/oauth/google/start")
    def google_oauth_start(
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

        cfg = gauth.load_google_oauth_config()
        if not cfg.enabled:
            if "application/json" in (request.headers.get("accept") or "").lower():
                raise HTTPException(
                    status_code=503,
                    detail="Google sign-in is not configured on this server yet.",
                )
            return _error_redirect(
                next_path,
                "Google sign-in is not configured yet.",
                mobile_redirect_uri=mobile_uri,
            )

        link_user_id: int | None = None
        if (mode or "").strip().lower() == "link":
            current_user = rt._extract_session_user(request, symon_session)
            if not current_user:
                return _error_redirect(next_path, "Sign in first before linking Google.", mobile_redirect_uri=mobile_uri)
            link_user_id = int(current_user["id"])

        nonce = secrets.token_urlsafe(32)
        code_verifier, code_challenge = gauth.generate_pkce_pair()
        state = gh.create_oauth_state(
            rt.auth_hook,
            provider=gauth.GOOGLE_PROVIDER,
            next_path=next_path,
            nonce=nonce,
            link_user_id=link_user_id,
            mobile_redirect_uri=mobile_uri,
            code_verifier=code_verifier,
        )
        redirect_uri = gauth.resolve_google_redirect_uri(
            cfg,
            scheme="https" if _is_https_request(request) else "http",
            host=_request_host(request),
        )
        authorize_url = gauth.build_google_authorize_url(
            client_id=cfg.client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=code_challenge,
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

    @router.get("/api/auth/google/callback")
    @router.get("/api/auth/oauth/google/callback")
    def google_oauth_callback(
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
        cfg = gauth.load_google_oauth_config()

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
                        provider=gauth.GOOGLE_PROVIDER,
                        nonce=symon_oauth_nonce,
                    )
                    next_path = st["next_path"]
                    mobile_uri = st["mobile_redirect_uri"]
                except gh.OAuthError:
                    pass
            return _finish_error(error_description or f"Google sign-in cancelled ({error}).")

        if not cfg.enabled:
            return _finish_error("Google sign-in is not configured on this server.")
        if not code.strip():
            return _finish_error("Google did not return an authorization code.")

        try:
            st = gh.consume_oauth_state(
                rt.auth_hook,
                raw_state=state,
                provider=gauth.GOOGLE_PROVIDER,
                nonce=symon_oauth_nonce,
            )
            next_path = st["next_path"]
            mobile_uri = st["mobile_redirect_uri"]
            link_user_id = st["link_user_id"]
            if link_user_id is not None:
                current_user = rt._extract_session_user(request, symon_session)
                if not current_user or int(current_user["id"]) != int(link_user_id):
                    return _finish_error("Your session changed while linking Google. Try again.")

            redirect_uri = gauth.resolve_google_redirect_uri(
                cfg,
                scheme="https" if _is_https_request(request) else "http",
                host=_request_host(request),
            )
            access_token = gauth.exchange_google_code(
                client_id=cfg.client_id,
                client_secret=cfg.client_secret,
                code=code.strip(),
                redirect_uri=redirect_uri,
                code_verifier=st.get("code_verifier", ""),
            )
            identity = gauth.fetch_google_identity(access_token)
            client_ip = rt._client_ip_from_request(request)
            raw_token, user, created = gh.resolve_or_provision_oauth_user(
                rt.auth_hook,
                provider=gauth.GOOGLE_PROVIDER,
                provider_user_id=identity["provider_user_id"],
                provider_login=identity["login"],
                verified_emails=identity["verified_emails"],
                owner_emails=cfg.owner_emails,
                link_user_id=link_user_id,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except gh.OAuthError as exc:
            return _finish_error(str(exc))

        if created or user.get("role") == "customer":
            rt.billing_hook.get_wallet(user["id"], user["email"])
        rt._record_login_result(rt._client_ip_from_request(request), user["email"], success=True)

        if mobile_uri:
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
        resp.delete_cookie(key=OAUTH_NONCE_COOKIE_NAME, path="/api/auth/")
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

    def _require_owner(user: dict[str, Any]) -> None:
        if str(user.get("role") or "").lower() != "owner":
            raise HTTPException(status_code=403, detail="Owner privileges required.")

    def _auth_integrations_payload(request: Request) -> dict[str, Any]:
        gh_cfg = gh.load_github_oauth_config()
        g_cfg = gauth.load_google_oauth_config()
        mail_cfg = email_hook.load_mail_config()
        scheme = "https" if _is_https_request(request) else "http"
        host = _request_host(request)
        callback_url = gh.resolve_redirect_uri(gh_cfg, scheme=scheme, host=host)
        google_callback_url = gauth.resolve_google_redirect_uri(g_cfg, scheme=scheme, host=host)
        homepage_url = gh_cfg.public_base_url or g_cfg.public_base_url or f"{scheme}://{host}"
        return {
            "ok": True,
            "keyring": runtime_keyring_status(),
            "github": {
                "enabled": gh_cfg.enabled,
                "client_id": gh_cfg.client_id,
                "has_client_secret": bool(gh_cfg.client_secret),
                "owner_logins": ", ".join(sorted(gh_cfg.owner_logins)),
                "public_base_url": gh_cfg.public_base_url or homepage_url,
                "homepage_url": homepage_url,
                "callback_url": callback_url,
                "start_url": "/api/auth/github/start?next=/administration/",
            },
            "google": {
                "enabled": g_cfg.enabled,
                "client_id": g_cfg.client_id,
                "has_client_secret": bool(g_cfg.client_secret),
                "owner_emails": ", ".join(sorted(g_cfg.owner_emails)),
                "public_base_url": g_cfg.public_base_url or homepage_url,
                "homepage_url": homepage_url,
                "callback_url": google_callback_url,
                "start_url": "/api/auth/google/start?next=/administration/",
            },
            "email": {
                "enabled": mail_cfg.enabled,
                "provider": mail_cfg.provider,
                "has_resend_api_key": bool(mail_cfg.resend_api_key),
                "smtp_host": mail_cfg.smtp_host,
                "smtp_port": mail_cfg.smtp_port,
                "smtp_user": mail_cfg.smtp_user,
                "has_smtp_password": bool(mail_cfg.smtp_password),
                "smtp_tls": mail_cfg.smtp_tls,
                "mail_from": mail_cfg.mail_from,
                "support_email": mail_cfg.support_email,
                "public_base_url": mail_cfg.public_base_url or homepage_url,
            },
        }

    @router.get("/api/admin/auth-integrations")
    def admin_get_auth_integrations(
        request: Request,
        user: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Owner-only non-secret status for GitHub OAuth & Password Reset Email."""
        _require_owner(user)
        return _auth_integrations_payload(request)

    @router.post("/api/admin/auth-integrations/github/manifest-init")
    def admin_github_manifest_init(
        request: Request,
        response: Response,
        user: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Generate a CSRF-bound GitHub App Manifest payload for 1-click GitHub App registration."""
        _require_owner(user)
        gh_cfg = gh.load_github_oauth_config()
        scheme = "https" if _is_https_request(request) else "http"
        host = _request_host(request)
        origin = (gh_cfg.public_base_url or f"{scheme}://{host}").rstrip("/")
        callback_url = f"{origin}/api/auth/github/callback"
        redirect_url = f"{origin}/api/admin/auth-integrations/github/manifest-callback"

        nonce = secrets.token_urlsafe(24)
        state = gh.create_oauth_state(
            rt.auth_hook,
            provider="github_manifest",
            next_path="/administration/settings/",
            nonce=nonce,
            link_user_id=int(user["id"]),
        )
        response.set_cookie(
            key=OAUTH_NONCE_COOKIE_NAME,
            value=nonce,
            max_age=OAUTH_STATE_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=_is_https_request(request),
            path="/api/",
        )
        manifest = {
            "name": "SyMoNeuRaL Sign-In",
            "url": origin,
            "description": "Sign in to SyMoNeuRaL with GitHub (read-only profile and verified email).",
            "hook_attributes": {
                "url": callback_url,
                "active": False,
            },
            "callback_urls": [callback_url],
            "redirect_url": redirect_url,
            "public": True,
            "default_permissions": {
                "emails": "read",
            },
            "default_events": [],
        }
        action_url = f"https://github.com/settings/apps/new?{urllib.parse.urlencode({'state': state})}"
        return {"ok": True, "action_url": action_url, "manifest": manifest}

    @router.get("/api/admin/auth-integrations/github/manifest-callback")
    def admin_github_manifest_callback(
        request: Request,
        code: str = Query(default=""),
        state: str = Query(default=""),
        symon_session: str | None = Cookie(default=None),
        symon_oauth_nonce: str | None = Cookie(default=None),
    ) -> RedirectResponse:
        """Complete 1-click GitHub App Manifest registration, save 0600 config, and hot-activate."""
        def _redir(params: dict[str, str]) -> RedirectResponse:
            r = RedirectResponse(f"/administration/settings/?{urllib.parse.urlencode(params)}", status_code=303)
            r.headers["Cache-Control"] = "no-store"
            r.delete_cookie(key=OAUTH_NONCE_COOKIE_NAME, path="/api/")
            return r

        session_user = rt._extract_session_user(request, symon_session)
        if not session_user or str(session_user.get("role") or "").lower() != "owner":
            return _redir({"github_error": "Owner sign-in is required to complete GitHub App setup."})

        nonce_val = symon_oauth_nonce or request.cookies.get(OAUTH_NONCE_COOKIE_NAME)
        try:
            st = gh.consume_oauth_state(
                rt.auth_hook,
                raw_state=state,
                provider="github_manifest",
                nonce=nonce_val,
            )
            if st.get("link_user_id") is not None and int(st["link_user_id"]) != int(session_user["id"]):
                raise gh.OAuthError("GitHub App setup state does not match your signed-in owner account.")
            creds = gh.exchange_github_manifest_code(code)
        except gh.OAuthError as exc:
            return _redir({"github_error": str(exc)})

        existing = gh.load_github_oauth_config()
        owners = set(existing.owner_logins)
        if creds.get("owner_login"):
            owners.add(str(creds["owner_login"]).strip().lower())
        scheme = "https" if _is_https_request(request) else "http"
        host = _request_host(request)
        origin = (existing.public_base_url or f"{scheme}://{host}").rstrip("/")

        save_runtime_env_file(
            "github_oauth.env",
            {
                "SYMON_GITHUB_OAUTH_CLIENT_ID": creds["client_id"],
                "SYMON_GITHUB_OAUTH_CLIENT_SECRET": creds["client_secret"],
                "SYMON_GITHUB_OWNER_LOGINS": ", ".join(sorted(owners)),
                "SYMON_PUBLIC_BASE_URL": origin,
            },
            header_comment="SyMoNeuRaL GitHub App OAuth runtime config (1-click manifest, chmod 600)",
        )
        return _redir({"github_connected": "1"})

    @router.put("/api/admin/auth-integrations/github")
    def admin_save_github_oauth_config(
        req: GitHubOAuthConfigUpdateRequest,
        request: Request,
        user: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Owner-only live save for GitHub OAuth 2.0 (writes 0600 env file, zero restart)."""
        _require_owner(user)
        existing = gh.load_github_oauth_config()
        if req.clear:
            save_runtime_env_file(
                "github_oauth.env",
                {
                    "SYMON_GITHUB_OAUTH_CLIENT_ID": "",
                    "SYMON_GITHUB_OAUTH_CLIENT_SECRET": "",
                    "SYMON_GITHUB_OWNER_LOGINS": "",
                    "SYMON_PUBLIC_BASE_URL": existing.public_base_url or "https://symoneural.com",
                },
                header_comment="SyMoNeuRaL GitHub OAuth 2.0 runtime config (owner-managed, chmod 600)",
            )
            return _auth_integrations_payload(request)

        client_id = req.client_id.strip()
        client_secret = req.client_secret.strip() or existing.client_secret
        owner_logins = ", ".join(
            tok.strip().lstrip("@")
            for tok in req.owner_logins.split(",")
            if tok.strip()
        )
        public_base_url = (req.public_base_url.strip() or "https://symoneural.com").rstrip("/")
        if not client_id:
            raise HTTPException(status_code=400, detail="GitHub Client ID is required.")
        if not client_secret:
            raise HTTPException(status_code=400, detail="GitHub Client Secret is required.")
        if not public_base_url.startswith(("https://", "http://")):
            raise HTTPException(status_code=400, detail="Public Base URL must start with https:// or http://.")

        save_runtime_env_file(
            "github_oauth.env",
            {
                "SYMON_GITHUB_OAUTH_CLIENT_ID": client_id,
                "SYMON_GITHUB_OAUTH_CLIENT_SECRET": client_secret,
                "SYMON_GITHUB_OWNER_LOGINS": owner_logins,
                "SYMON_PUBLIC_BASE_URL": public_base_url,
            },
            header_comment="SyMoNeuRaL GitHub OAuth 2.0 runtime config (owner-managed, chmod 600)",
        )
        return _auth_integrations_payload(request)

    @router.put("/api/admin/auth-integrations/google")
    def admin_save_google_oauth_config(
        req: GoogleOAuthConfigUpdateRequest,
        request: Request,
        user: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Owner-only live save for Google OAuth 2.0 / OIDC (writes 0600 env file, zero restart)."""
        _require_owner(user)
        existing = gauth.load_google_oauth_config()
        if req.clear:
            save_runtime_env_file(
                "google_oauth.env",
                {
                    "SYMON_GOOGLE_OAUTH_CLIENT_ID": "",
                    "SYMON_GOOGLE_OAUTH_CLIENT_SECRET": "",
                    "SYMON_GOOGLE_OWNER_EMAILS": "",
                    "SYMON_PUBLIC_BASE_URL": existing.public_base_url or "https://symoneural.com",
                },
                header_comment="SyMoNeuRaL Google OAuth 2.0 / OIDC runtime config (owner-managed, chmod 600)",
            )
            return _auth_integrations_payload(request)

        client_id = req.client_id.strip()
        client_secret = req.client_secret.strip() or existing.client_secret
        owner_emails = ", ".join(
            tok.strip().lower()
            for tok in req.owner_emails.split(",")
            if tok.strip() and "@" in tok
        )
        public_base_url = (req.public_base_url.strip() or "https://symoneural.com").rstrip("/")
        if not client_id:
            raise HTTPException(status_code=400, detail="Google Client ID is required.")
        if not client_secret:
            raise HTTPException(status_code=400, detail="Google Client Secret is required.")
        if not public_base_url.startswith(("https://", "http://")):
            raise HTTPException(status_code=400, detail="Public Base URL must start with https:// or http://.")

        save_runtime_env_file(
            "google_oauth.env",
            {
                "SYMON_GOOGLE_OAUTH_CLIENT_ID": client_id,
                "SYMON_GOOGLE_OAUTH_CLIENT_SECRET": client_secret,
                "SYMON_GOOGLE_OWNER_EMAILS": owner_emails,
                "SYMON_PUBLIC_BASE_URL": public_base_url,
            },
            header_comment="SyMoNeuRaL Google OAuth 2.0 / OIDC runtime config (owner-managed, chmod 600)",
        )
        return _auth_integrations_payload(request)

    @router.put("/api/admin/auth-integrations/email")
    def admin_save_mail_config(
        req: MailConfigUpdateRequest,
        request: Request,
        user: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Owner-only live save for Password Reset transactional email (writes 0600 env file, zero restart)."""
        _require_owner(user)
        existing = email_hook.load_mail_config()
        mail_from = req.mail_from.strip() or email_hook.DEFAULT_MAIL_FROM
        support_email = req.support_email.strip() or email_hook.DEFAULT_SUPPORT_EMAIL
        public_base_url = (req.public_base_url.strip() or "https://symoneural.com").rstrip("/")

        if req.clear:
            save_runtime_env_file(
                "mail.env",
                {
                    "SYMON_RESEND_API_KEY": "",
                    "SYMON_SMTP_HOST": "",
                    "SYMON_SMTP_PORT": "587",
                    "SYMON_SMTP_USER": "",
                    "SYMON_SMTP_PASSWORD": "",
                    "SYMON_SMTP_TLS": "starttls",
                    "SYMON_MAIL_FROM": mail_from,
                    "SYMON_SUPPORT_EMAIL": support_email,
                    "SYMON_PUBLIC_BASE_URL": public_base_url,
                },
                header_comment="SyMoNeuRaL transactional email runtime config (owner-managed, chmod 600)",
            )
            return _auth_integrations_payload(request)

        provider = req.provider.strip().lower()
        if provider == "resend":
            api_key = req.resend_api_key.strip() or existing.resend_api_key
            if not api_key:
                raise HTTPException(status_code=400, detail="Resend API key is required.")
            save_runtime_env_file(
                "mail.env",
                {
                    "SYMON_RESEND_API_KEY": api_key,
                    "SYMON_SMTP_HOST": "",
                    "SYMON_SMTP_PORT": "587",
                    "SYMON_SMTP_USER": "",
                    "SYMON_SMTP_PASSWORD": "",
                    "SYMON_SMTP_TLS": "starttls",
                    "SYMON_MAIL_FROM": mail_from,
                    "SYMON_SUPPORT_EMAIL": support_email,
                    "SYMON_PUBLIC_BASE_URL": public_base_url,
                },
                header_comment="SyMoNeuRaL transactional email runtime config (owner-managed, chmod 600)",
            )
            return _auth_integrations_payload(request)

        if provider == "smtp":
            smtp_host = req.smtp_host.strip()
            smtp_user = req.smtp_user.strip()
            smtp_password = req.smtp_password.strip() or existing.smtp_password
            smtp_tls = req.smtp_tls.strip().lower()
            if smtp_tls not in ("starttls", "ssl", "none"):
                smtp_tls = "starttls"
            if not smtp_host:
                raise HTTPException(status_code=400, detail="SMTP host is required.")
            save_runtime_env_file(
                "mail.env",
                {
                    "SYMON_RESEND_API_KEY": "",
                    "SYMON_SMTP_HOST": smtp_host,
                    "SYMON_SMTP_PORT": str(int(req.smtp_port)),
                    "SYMON_SMTP_USER": smtp_user,
                    "SYMON_SMTP_PASSWORD": smtp_password,
                    "SYMON_SMTP_TLS": smtp_tls,
                    "SYMON_MAIL_FROM": mail_from,
                    "SYMON_SUPPORT_EMAIL": support_email,
                    "SYMON_PUBLIC_BASE_URL": public_base_url,
                },
                header_comment="SyMoNeuRaL transactional email runtime config (owner-managed, chmod 600)",
            )
            return _auth_integrations_payload(request)

        raise HTTPException(status_code=400, detail="Provider must be 'resend' or 'smtp'.")

    @router.post("/api/admin/auth-integrations/email/test")
    def admin_test_mail_config(
        req: MailTestRequest,
        request: Request,
        user: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        """Send a real test password-reset email using the saved mail config (owner-only)."""
        _require_owner(user)
        cfg = email_hook.load_mail_config()
        if not cfg.enabled:
            raise HTTPException(status_code=400, detail="Save your Resend API key or SMTP settings first.")
        target_email = (req.to_email or str(user.get("email") or "")).strip().lower()
        if "@" not in target_email:
            raise HTTPException(status_code=400, detail="Valid recipient email is required.")
        scheme = "https" if _is_https_request(request) else "http"
        origin = cfg.public_base_url or f"{scheme}://{_request_host(request)}"
        try:
            res = email_hook.send_password_reset_email(
                to_email=target_email,
                reset_url=f"{origin}/symonchat/?auth=signin",
                expires_minutes=30,
                cfg=cfg,
            )
        except email_hook.MailDeliveryError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"ok": True, "provider": res["provider"], "sent_to": target_email}

    return router
