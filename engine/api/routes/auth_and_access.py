"""Authentication, route-permission RBAC, user, session, and admin token routes."""
from __future__ import annotations

from typing import Any
import urllib.parse

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse

from engine.api.hooks.auth_hook import AccessChangedError, SESSION_COOKIE_NAME, SESSION_TTL_SECONDS
from engine.api.hooks.email_hook import (
    MailDeliveryError,
    load_mail_config,
    mail_transport_status,
    send_magic_login_email,
    send_password_reset_email,
)
from engine.api.hooks.github_oauth import public_oauth_providers, safe_next_path
from engine.api.schemas import (
    ApplyRouteAccessRequest,
    ChangePasswordRequest,
    CreateApiTokenRequest,
    CreateRouteRequest,
    CreateUserRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MagicLinkRequest,
    MagicLinkVerifyRequest,
    RegisterRequest,
    SetAccessRequest,
    SetupPasswordRequest,
    UpdateRouteRequest,
    UpdateUserRequest,
)


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/auth/status")
    def auth_status(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        user = rt._extract_session_user(request, symon_session)
        token_ok = False
        if rt.ADMIN_TOKEN and authorization and authorization.startswith("Bearer "):
            token_ok = authorization.removeprefix("Bearer ").strip() == rt.ADMIN_TOKEN
        enforced = bool(rt.REQUIRE_AUTH_ENV or rt.ADMIN_TOKEN or rt._is_remote_host(request))
        mail_status = mail_transport_status()
        return {
            "auth_required": enforced,
            "token_enabled": bool(rt.ADMIN_TOKEN),
            "authorized": bool(user is not None or token_ok or not enforced),
            "authenticated": user is not None,
            "user": user,
            "oauth_providers": public_oauth_providers(),
            "passkeys_enabled": True,
            "passwordless_email_enabled": bool(mail_status["enabled"]),
            "password_storage_mode": "optional_minimal",
            "password_reset_email_enabled": bool(mail_status["enabled"]),
            "support_email": str(mail_status["support_email"]),
            "customer_chat_status": rt._customer_chat_status_payload(),
        }

    @router.post("/api/auth/login")
    def auth_login(req: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        client_ip = rt._client_ip_from_request(request)
        rt._check_login_rate_limit(client_ip, req.email)
        try:
            raw_token, user = rt.auth_hook.authenticate_and_create_session(
                req.email,
                req.password,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except (ValueError, PermissionError) as exc:
            rt._record_login_result(client_ip, req.email, success=False)
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        rt._record_login_result(client_ip, req.email, success=True)

        is_https = (request.headers.get("x-forwarded-proto") or request.url.scheme).lower() == "https"
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=raw_token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        default_redirect = "/administration/" if user["role"] in ("owner", "admin") else "/symonchat/"
        return {"ok": True, "user": user, "redirect": default_redirect}

    @router.post("/api/auth/register")
    def auth_register(req: RegisterRequest, request: Request, response: Response) -> dict[str, Any]:
        """Public commercial customer signup (0 starter tokens, redirected straight to /symonchat/)."""
        client_ip = rt._client_ip_from_request(request)
        rt._check_signup_rate_limit(client_ip)
        try:
            raw_token, user = rt.auth_hook.register_customer(
                req.email,
                req.password,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        rt.billing_hook.get_wallet(user["id"], user["email"])
        is_https = (request.headers.get("x-forwarded-proto") or request.url.scheme).lower() == "https"
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=raw_token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        return {"ok": True, "user": user, "redirect": "/symonchat/"}

    @router.post("/api/auth/logout")
    def auth_logout(
        request: Request,
        response: Response,
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        token = symon_session or request.cookies.get(SESSION_COOKIE_NAME)
        rt.auth_hook.revoke_session_token(token)
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
        return {"ok": True}

    @router.get("/api/auth/me")
    def auth_me(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any]:
        user = rt._extract_session_user(request, symon_session)
        return {"authenticated": user is not None, "user": user}

    @router.get("/api/auth/check")
    def auth_check(
        request: Request,
        route: str = Query(default=""),
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Server-side route permission check (also compatible with Caddy forward_auth via X-Forwarded-Uri)."""
        target_route = route.strip() or request.headers.get("x-forwarded-uri", "/").split("?")[0]
        user = rt._extract_session_user(request, symon_session)
        res = rt.auth_hook.check_route_access(target_route, user)
        if not res["allowed"]:
            raise HTTPException(status_code=int(res.get("status", 401)), detail=res["reason"])
        return {"ok": True, **res, "email": user["email"] if user else None}

    @router.post("/api/auth/forgot-password")
    def auth_forgot_password(req: ForgotPasswordRequest, request: Request) -> dict[str, Any]:
        """Self-service password reset request (rate-limited, anti-enumeration, 30-min single-use link)."""
        client_ip = rt._client_ip_from_request(request)
        raw_email = (req.email or "").strip().lower()
        if "@" not in raw_email or "." not in raw_email.split("@", 1)[-1]:
            raise HTTPException(status_code=400, detail="Enter a valid email address.")
        if hasattr(rt, "_check_password_reset_rate_limit"):
            rt._check_password_reset_rate_limit(client_ip, raw_email)

        cfg = load_mail_config()
        if not cfg.enabled:
            providers = public_oauth_providers()
            enabled_names = [
                label
                for key, label in (("google", "Google"), ("github", "GitHub"))
                if providers.get(key, {}).get("enabled")
            ]
            if enabled_names:
                hint = f"Sign in with {' or '.join(enabled_names)} or contact {cfg.support_email}."
            else:
                hint = f"Contact {cfg.support_email} for assistance."
            raise HTTPException(
                status_code=503,
                detail=f"Automated password reset email is not enabled yet. {hint}",
            )

        user = rt.auth_hook.get_active_user_by_email(raw_email)
        if user is not None:
            inv = rt.auth_hook.create_invite_token(int(user["id"]), ttl_seconds=1800)
            proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip().lower()
            host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "symoneural.com").split(",")[0].strip()
            origin = cfg.public_base_url or f"{'https' if proto == 'https' else 'http'}://{host}"
            reset_route = "/administration/" if user.get("role") in ("owner", "admin") else "/symonchat/"
            reset_url = f"{origin}{reset_route}?setup={inv['token']}"
            try:
                send_password_reset_email(
                    to_email=str(user["email"]),
                    reset_url=reset_url,
                    expires_minutes=30,
                    cfg=cfg,
                )
            except MailDeliveryError as exc:
                raise HTTPException(
                    status_code=503,
                    detail=f"Could not deliver password reset email right now. Please try again or contact {cfg.support_email}.",
                ) from exc

        return {
            "ok": True,
            "message": "If an account exists for that email address, a password reset link has been sent. Check your inbox and spam folder.",
        }

    @router.post("/api/auth/setup-password")
    def auth_setup_password(req: SetupPasswordRequest, request: Request) -> dict[str, Any]:
        try:
            res = rt.auth_hook.consume_invite_and_set_password(req.token, req.new_password)
            if res.get("email"):
                rt._record_login_result(rt._client_ip_from_request(request), str(res["email"]), success=True)
            return {"ok": True, **res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/auth/change-password")
    def auth_change_password(
        req: ChangePasswordRequest,
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        try:
            rt.auth_hook.change_own_password(user["id"], req.current_password, req.new_password)
            return {"ok": True}
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/auth/password")
    def auth_remove_password(
        user: dict[str, Any] = Depends(rt.require_logged_in_user),
    ) -> dict[str, Any]:
        """Erase the authenticated user's stored password hash (zero password stored in SQLite)."""
        allow_email = bool(mail_transport_status().get("enabled"))
        try:
            removed = rt.auth_hook.remove_own_password(int(user["id"]), allow_email_fallback=allow_email)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        updated = rt.auth_hook.get_user_by_id(int(user["id"]))
        return {"ok": True, "removed": removed, "user": updated}

    @router.post("/api/auth/magic-link/request")
    def auth_magic_link_request(req: MagicLinkRequest, request: Request) -> dict[str, Any]:
        """Send a single-use 15-minute passwordless email sign-in link (stores zero password)."""
        client_ip = rt._client_ip_from_request(request)
        raw_email = (req.email or "").strip().lower()
        if "@" not in raw_email or "." not in raw_email.split("@", 1)[-1]:
            raise HTTPException(status_code=400, detail="Enter a valid email address.")
        if hasattr(rt, "_check_magic_link_rate_limit"):
            rt._check_magic_link_rate_limit(client_ip, raw_email)

        cfg = load_mail_config()
        if not cfg.enabled:
            raise HTTPException(
                status_code=503,
                detail="Passwordless email links are not enabled yet. Sign in with a Passkey, Google, or GitHub.",
            )

        next_path = safe_next_path(req.next_path, default="/symonchat/")
        try:
            tok = rt.auth_hook.create_magic_login_token(
                raw_email,
                next_path=next_path,
                allow_signup=bool(req.allow_signup),
                ttl_seconds=900,
            )
        except (KeyError, PermissionError):
            # Anti-enumeration: return identical 200 notice without disclosing account state.
            return {
                "ok": True,
                "message": "If that email is eligible, a single-use sign-in link has been sent. Check your inbox.",
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip().lower()
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "symoneural.com").split(",")[0].strip()
        origin = cfg.public_base_url or f"{'https' if proto == 'https' else 'http'}://{host}"
        login_url = f"{origin}/api/auth/magic-link/verify?{urllib.parse.urlencode({'token': tok['token']})}"
        try:
            send_magic_login_email(
                to_email=tok["email"],
                login_url=login_url,
                expires_minutes=15,
                cfg=cfg,
            )
        except MailDeliveryError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Could not deliver sign-in email right now. Try again or contact {cfg.support_email}.",
            ) from exc

        return {
            "ok": True,
            "message": "If that email is eligible, a single-use sign-in link has been sent. Check your inbox.",
        }

    @router.get("/api/auth/magic-link/verify")
    def auth_magic_link_verify_get(
        request: Request,
        token: str = Query(default=""),
    ) -> RedirectResponse:
        """One-click email sign-in link verification -> sets 7-day HttpOnly cookie and redirects."""
        client_ip = rt._client_ip_from_request(request)
        try:
            raw_session, user, next_path, created = rt.auth_hook.consume_magic_login_token(
                token,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except (ValueError, PermissionError) as exc:
            q = urllib.parse.urlencode({"auth": "signin", "oauth_error": str(exc)})
            resp = RedirectResponse(f"/symonchat/?{q}", status_code=303)
            resp.headers["Cache-Control"] = "no-store"
            return resp

        if created or user.get("role") == "customer":
            rt.billing_hook.get_wallet(user["id"], user["email"])
        rt._record_login_result(client_ip, user["email"], success=True)

        destination = safe_next_path(next_path, default="/symonchat/")
        if user.get("role") not in ("owner", "admin") and destination.startswith("/administration"):
            destination = "/symonchat/"
        elif user.get("role") in ("owner", "admin") and destination == "/administration":
            destination = "/administration/"

        is_https = (request.headers.get("x-forwarded-proto") or request.url.scheme).lower() == "https"
        resp = RedirectResponse(destination, status_code=303)
        resp.headers["Cache-Control"] = "no-store"
        resp.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=raw_session,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        return resp

    @router.post("/api/auth/magic-link/verify")
    def auth_magic_link_verify_post(
        req: MagicLinkVerifyRequest,
        request: Request,
        response: Response,
    ) -> dict[str, Any]:
        """JSON variant for verifying a single-use passwordless email sign-in token."""
        client_ip = rt._client_ip_from_request(request)
        try:
            raw_session, user, next_path, created = rt.auth_hook.consume_magic_login_token(
                req.token,
                user_agent=request.headers.get("user-agent", ""),
                ip_addr=client_ip,
            )
        except (ValueError, PermissionError) as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        if created or user.get("role") == "customer":
            rt.billing_hook.get_wallet(user["id"], user["email"])
        rt._record_login_result(client_ip, user["email"], success=True)
        is_https = (request.headers.get("x-forwarded-proto") or request.url.scheme).lower() == "https"
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=raw_session,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        destination = safe_next_path(next_path, default="/symonchat/")
        if user.get("role") not in ("owner", "admin") and destination.startswith("/administration"):
            destination = "/symonchat/"
        return {"ok": True, "user": user, "created_user": created, "redirect": destination}

    @router.get("/api/admin/users")
    def admin_list_users(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, "users": rt.auth_hook.list_users()}

    @router.post("/api/admin/users")
    def admin_create_user(
        req: CreateUserRequest,
        actor: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            rt.auth_hook.assert_can_assign_role(actor, req.role)
            user = rt.auth_hook.create_user(req.email, role=req.role, password=req.password)
            return {"ok": True, "user": user}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/api/admin/users/{user_id}")
    def admin_update_user(
        user_id: int,
        req: UpdateUserRequest,
        actor: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            user = rt.auth_hook.update_user(user_id, actor=actor, role=req.role, active=req.active)
            return {"ok": True, "user": user}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/admin/users/{user_id}/invite")
    def admin_create_invite(
        user_id: int,
        actor: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            rt.auth_hook.assert_can_manage_account(actor, user_id)
            inv = rt.auth_hook.create_invite_token(user_id)
            return {"ok": True, "invite": inv}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/api/admin/routes")
    def admin_list_routes(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, "routes": rt.auth_hook.list_routes()}

    @router.post("/api/admin/routes")
    def admin_create_route(
        req: CreateRouteRequest,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            route = rt.auth_hook.create_route(
                slug=req.slug,
                name=req.name,
                target_url=req.target_url,
                is_public=req.is_public,
                description=req.description,
            )
            return {"ok": True, "route": route}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/api/admin/routes/{route_id}")
    def admin_update_route(
        route_id: int,
        req: UpdateRouteRequest,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            route = rt.auth_hook.update_route(
                route_id,
                name=req.name,
                target_url=req.target_url,
                is_public=req.is_public,
                description=req.description,
            )
            return {"ok": True, "route": route}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/admin/routes/{route_id}")
    def admin_delete_route(
        route_id: int,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            rt.auth_hook.delete_route(route_id)
            return {"ok": True}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.put("/api/admin/access")
    def admin_set_access(
        req: SetAccessRequest,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            res = rt.auth_hook.set_user_route_access(req.user_id, req.route_id, req.allowed)
            return {"ok": True, **res}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.put("/api/admin/access/apply")
    def admin_apply_access(
        req: ApplyRouteAccessRequest,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            user = rt.auth_hook.apply_user_route_access(req.user_id, [change.model_dump() for change in req.changes])
            return {"ok": True, "user": user}
        except AccessChangedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/admin/sessions")
    def admin_list_sessions(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, "sessions": rt.auth_hook.list_sessions()}

    @router.delete("/api/admin/sessions/{session_id}")
    def admin_revoke_session(
        session_id: int,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        return {"ok": True, "revoked": rt.auth_hook.revoke_session_by_id(session_id)}

    @router.get("/api/admin/tokens")
    def admin_list_tokens(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, "tokens": rt.auth_hook.list_api_tokens()}

    @router.post("/api/admin/tokens")
    def admin_create_token(
        req: CreateApiTokenRequest,
        actor: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        try:
            # A token bound to the owner acts as the owner on bearer routes, so only an owner may mint one.
            rt.auth_hook.assert_can_manage_account(actor, req.user_id)
            tok = rt.auth_hook.create_api_token(req.user_id, label=req.label, scope=req.scope)
            return {"ok": True, "token": tok}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.delete("/api/admin/tokens/{token_id}")
    def admin_revoke_token(
        token_id: int,
        _: dict[str, Any] = Depends(rt.require_logged_in_admin),
    ) -> dict[str, Any]:
        return {"ok": True, "revoked": rt.auth_hook.revoke_api_token(token_id)}

    return router
