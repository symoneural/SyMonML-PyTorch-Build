"""Authentication, RBAC dependencies, CORS/CSRF/Sigils middleware, and rate-limit guards."""
from __future__ import annotations

import json
import os
import threading
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import urlparse

from fastapi import Cookie, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from engine.api.hooks.auth_hook import SESSION_COOKIE_NAME
from engine.api.hooks.billing_hook import InsufficientTokensError, image_token_cost

CUSTOMER_CHAT_OFF_MESSAGE = (
    "Chat is temporarily unavailable. An administrator has paused new chat generations. "
    "Sign-in, history, administration, and training remain available. "
    "An already streaming response will finish; please try again in a few minutes."
)

_AUTH_RL_LOCK = threading.Lock()
_AUTH_LOGIN_FAILS: dict[tuple[int, str], deque[float]] = defaultdict(deque)
_AUTH_SIGNUP_HITS: dict[tuple[int, str], deque[float]] = defaultdict(deque)
_AUTH_RESET_HITS: dict[tuple[int, str], deque[float]] = defaultdict(deque)

_RAVEN_RL_LOCK = threading.Lock()
_RAVEN_RATE_HITS: dict[str, deque[float]] = defaultdict(deque)


def is_remote_host(request: Request) -> bool:
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].strip().lower()
    return bool(host) and host not in ("127.0.0.1", "localhost", "::1")


def extract_session_user(
    rt: Any,
    request: Request,
    symon_session: str | None = None,
) -> dict[str, Any] | None:
    token = symon_session or request.cookies.get(SESSION_COOKIE_NAME)
    return rt.auth_hook.get_session_user(token)


def caller_is_admin(
    rt: Any,
    request: Request,
    authorization: str | None = None,
    symon_session: str | None = None,
) -> bool:
    """Return True only when the caller holds owner/admin session or Bearer privileges."""
    user = rt._extract_session_user(request, symon_session)
    if user is not None:
        return user.get("role") in ("owner", "admin")
    if authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if rt.ADMIN_TOKEN and provided == rt.ADMIN_TOKEN:
            return True
        if rt.auth_hook.verify_api_token(provided, required_scope="symontraining") is not None:
            return True
    return False


def active_context_window(cpp_state: dict[str, Any] | None = None) -> int:
    """Resolve the active per-slot inference context window from live runtime state or env.

    With `CPP_CTX_SIZE=16384` and `CPP_PARALLEL=2`, llama.cpp allocates a 16,384-token
    KV pool across 2 slots (8,192 guaranteed per concurrent slot). Never over-advertise
    the raw pool total as per-slot capacity when parallel slots > 1.
    """
    from engine.api.hooks.cpp_stdio_client import DEFAULT_CPP_CTX_SIZE, DEFAULT_CPP_PARALLEL

    if isinstance(cpp_state, dict):
        try:
            slot_ctx = int(cpp_state.get("slot_n_ctx") or 0)
            if slot_ctx > 0:
                return slot_ctx
        except (TypeError, ValueError):
            pass
    try:
        env_ctx = int(os.environ.get("CPP_CTX_SIZE", str(DEFAULT_CPP_CTX_SIZE)) or DEFAULT_CPP_CTX_SIZE)
        env_par = max(1, int(os.environ.get("CPP_PARALLEL", str(DEFAULT_CPP_PARALLEL)) or DEFAULT_CPP_PARALLEL))
        if env_ctx > 0:
            return max(512, env_ctx // env_par)
    except (TypeError, ValueError):
        pass
    return max(512, DEFAULT_CPP_CTX_SIZE // DEFAULT_CPP_PARALLEL)


def resolve_chat_or_admin_caller(
    rt: Any,
    request: Request,
    authorization: str | None,
    symon_session: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    user = rt._extract_session_user(request, symon_session)
    if user is not None:
        return user, user["role"] in ("owner", "admin")
    if authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if (rt.ADMIN_TOKEN and provided == rt.ADMIN_TOKEN) or (
            rt.auth_hook.verify_api_token(provided, required_scope="symontraining") is not None
        ):
            return None, True
        cust_tok = rt.auth_hook.verify_customer_api_token(provided)
        if cust_tok is not None:
            u = rt.auth_hook.get_user_by_id(int(cust_tok["user_id"]))
            if u is not None:
                return u, u["role"] in ("owner", "admin")
    return None, False


def client_ip_from_request(request: Request) -> str:
    direct = request.client.host if request.client else ""
    if direct in ("", "127.0.0.1", "::1"):
        fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if fwd:
            return fwd
    return direct or "unknown"


def _prune_window(dq: deque[float], now: float, window_s: float) -> None:
    cutoff = now - window_s
    while dq and dq[0] < cutoff:
        dq.popleft()


def check_login_rate_limit(rt: Any, client_ip: str, email: str) -> None:
    now = time.monotonic()
    hook_id = id(rt.auth_hook)
    acct_key = (hook_id, f"acct:{client_ip}:{(email or '').strip().lower()}")
    ip_key = (hook_id, f"ip:{client_ip}")
    with _AUTH_RL_LOCK:
        acct_q = _AUTH_LOGIN_FAILS[acct_key]
        ip_q = _AUTH_LOGIN_FAILS[ip_key]
        _prune_window(acct_q, now, 300.0)
        _prune_window(ip_q, now, 300.0)
        if len(acct_q) >= 10 or len(ip_q) >= 30:
            oldest = acct_q[0] if len(acct_q) >= 10 else ip_q[0]
            wait_s = max(1, min(300, int(300.0 - (now - oldest)) + 1))
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed sign-in attempts. Wait {wait_s} seconds and try again, or sign in with a Passkey or linked provider.",
                headers={"Retry-After": str(wait_s)},
            )


def record_login_result(rt: Any, client_ip: str, email: str, *, success: bool) -> None:
    now = time.monotonic()
    hook_id = id(rt.auth_hook)
    acct_key = (hook_id, f"acct:{client_ip}:{(email or '').strip().lower()}")
    ip_key = (hook_id, f"ip:{client_ip}")
    with _AUTH_RL_LOCK:
        if success:
            _AUTH_LOGIN_FAILS.pop(acct_key, None)
            return
        _AUTH_LOGIN_FAILS[acct_key].append(now)
        _AUTH_LOGIN_FAILS[ip_key].append(now)


def check_signup_rate_limit(rt: Any, client_ip: str) -> None:
    now = time.monotonic()
    hook_id = id(rt.auth_hook)
    key = (hook_id, client_ip)
    with _AUTH_RL_LOCK:
        dq = _AUTH_SIGNUP_HITS[key]
        _prune_window(dq, now, 3600.0)
        if len(dq) >= 20:
            raise HTTPException(
                status_code=429,
                detail="Too many registration attempts from this network. Try again shortly.",
                headers={"Retry-After": "300"},
            )
        dq.append(now)


def check_password_reset_rate_limit(rt: Any, client_ip: str, email: str) -> None:
    """Rate-limit password-reset email requests (max 3 / 15 min per email, 10 / 15 min per IP)."""
    now = time.monotonic()
    hook_id = id(rt.auth_hook)
    norm_email = (email or "").strip().lower()
    email_key = (hook_id, f"reset_email:{norm_email}")
    ip_key = (hook_id, f"reset_ip:{client_ip}")
    with _AUTH_RL_LOCK:
        eq = _AUTH_RESET_HITS[email_key]
        iq = _AUTH_RESET_HITS[ip_key]
        _prune_window(eq, now, 900.0)
        _prune_window(iq, now, 900.0)
        if len(eq) >= 3 or len(iq) >= 10:
            oldest = eq[0] if len(eq) >= 3 else iq[0]
            wait_s = max(1, min(900, int(900.0 - (now - oldest)) + 1))
            raise HTTPException(
                status_code=429,
                detail=f"Too many password reset requests. Please wait {wait_s} seconds before trying again.",
                headers={"Retry-After": str(wait_s)},
            )
        eq.append(now)
        iq.append(now)


def check_magic_link_rate_limit(rt: Any, client_ip: str, email: str) -> None:
    """Rate-limit passwordless email sign-in link requests (max 5 / 15m per email, 15 / 15m per IP)."""
    now = time.monotonic()
    hook_id = id(rt.auth_hook)
    norm_email = (email or "").strip().lower()
    email_key = (hook_id, f"magic_email:{norm_email}")
    ip_key = (hook_id, f"magic_ip:{client_ip}")
    with _AUTH_RL_LOCK:
        eq = _AUTH_RESET_HITS[email_key]
        iq = _AUTH_RESET_HITS[ip_key]
        _prune_window(eq, now, 900.0)
        _prune_window(iq, now, 900.0)
        if len(eq) >= 5 or len(iq) >= 15:
            oldest = eq[0] if len(eq) >= 5 else iq[0]
            wait_s = max(1, min(900, int(900.0 - (now - oldest)) + 1))
            raise HTTPException(
                status_code=429,
                detail=f"Too many sign-in link requests. Wait {wait_s} seconds and try again.",
                headers={"Retry-After": str(wait_s)},
            )
        eq.append(now)
        iq.append(now)


def make_auth_dependencies(rt: Any) -> dict[str, Any]:
    """Create FastAPI `Depends` callables bound cleanly to the late-bound runtime proxy."""

    def require_logged_in_user(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any]:
        user = rt._extract_session_user(request, symon_session)
        if not user:
            raise HTTPException(status_code=401, detail="Login required.")
        return user

    def require_logged_in_admin(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any]:
        user = rt._extract_session_user(request, symon_session)
        if not user:
            raise HTTPException(status_code=401, detail="Administrator login required.")
        if user["role"] not in ("owner", "admin"):
            raise HTTPException(status_code=403, detail="Administrator privileges required.")
        return user

    def require_admin_auth(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> None:
        user = rt._extract_session_user(request, symon_session)
        if user is not None:
            if user["role"] in ("owner", "admin"):
                return
            raise HTTPException(status_code=403, detail="SymonTraining and admin controls are restricted to owners/admins.")

        if authorization and authorization.startswith("Bearer "):
            provided = authorization.removeprefix("Bearer ").strip()
            if rt.ADMIN_TOKEN and provided == rt.ADMIN_TOKEN:
                return
            if rt.auth_hook.verify_api_token(provided, required_scope="symontraining") is not None:
                return
            raise HTTPException(status_code=403, detail="Invalid or revoked Bearer token.")

        if rt.REQUIRE_AUTH_ENV or rt.ADMIN_TOKEN or is_remote_host(request):
            raise HTTPException(status_code=401, detail="Owner/Admin authentication required.")

    def require_session_or_customer_bearer(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Authenticate either a logged-in session user OR a valid scoped Bearer API key."""
        user = rt._extract_session_user(request, symon_session)
        if user is not None:
            return user
        if authorization and authorization.startswith("Bearer "):
            provided = authorization.removeprefix("Bearer ").strip()
            if rt.ADMIN_TOKEN and provided == rt.ADMIN_TOKEN:
                return {"id": 0, "email": "admin-token@symoneural.local", "role": "owner", "active": True}
            adm_tok = rt.auth_hook.verify_api_token(provided, required_scope="symontraining")
            if adm_tok is not None:
                uid = adm_tok.get("user_id", adm_tok.get("id"))
                if uid is not None:
                    adm_user = rt.auth_hook.get_user_by_id(int(uid))
                    if adm_user is not None:
                        return adm_user
            cust_tok = rt.auth_hook.verify_customer_api_token(provided)
            if cust_tok is not None:
                cust_user = rt.auth_hook.get_user_by_id(int(cust_tok["user_id"]))
                if cust_user is not None:
                    return cust_user
            raise HTTPException(status_code=401, detail="Invalid or revoked Bearer token.")
        raise HTTPException(status_code=401, detail="Authentication required.")

    return {
        "require_logged_in_user": require_logged_in_user,
        "require_logged_in_admin": require_logged_in_admin,
        "require_admin_auth": require_admin_auth,
        "_require_session_or_customer_bearer": require_session_or_customer_bearer,
    }


def make_ravencalc_guard(rt: Any):
    """Build the rate-limited + 1-token-metered request guard for standalone RavenCalc endpoints."""

    def _ravencalc_request_guard(request: Request, op_label: str, idem_key: str = "") -> dict[str, Any] | None:
        client_ip = (request.client.host if request.client else "") or "127.0.0.1"
        raw_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].strip().lower()
        remote_real = bool(raw_host) and raw_host not in ("127.0.0.1", "localhost", "::1", "testserver", "testclient")
        has_creds = bool(request.cookies.get(SESSION_COOKIE_NAME) or (request.headers.get("authorization") or "").startswith("Bearer "))
        enforce_auth = bool(rt.REQUIRE_AUTH_ENV or os.environ.get("SYMON_REQUIRE_AUTH", "0") == "1" or remote_real or has_creds)

        user: dict[str, Any] | None = None
        if enforce_auth:
            user = rt._require_session_or_customer_bearer(
                request,
                authorization=request.headers.get("authorization"),
                symon_session=request.cookies.get(SESSION_COOKIE_NAME),
            )
            is_admin = bool(user.get("role") in ("owner", "admin"))
            if not is_admin and not rt._customer_chat_enabled():
                raise HTTPException(status_code=503, detail=CUSTOMER_CHAT_OFF_MESSAGE)
            if not is_admin and os.environ.get("SYMON_PORTAL_ENFORCE_LOCAL_GRANTS", "0") == "1":
                if user.get("session_id"):
                    grants = rt.auth_hook.account_app_grants(user["id"], user["session_id"])
                    allowed = bool({"/ravencalc", "/calculate"} & grants)
                else:
                    allowed = bool(
                        rt.auth_hook.check_route_access("/ravencalc", user).get("allowed")
                        or rt.auth_hook.check_route_access("/calculate", user).get("allowed")
                    )
                if not allowed:
                    raise HTTPException(status_code=403, detail="RavenCalc is not enabled for this account.")
        rl_key = f"u:{user['id']}" if user else f"ip:{client_ip}"
        now = time.monotonic()
        with _RAVEN_RL_LOCK:
            dq = _RAVEN_RATE_HITS[rl_key]
            while dq and now - dq[0] > 60.0:
                dq.popleft()
            if len(dq) >= 90:
                raise HTTPException(status_code=429, detail="RavenCalc rate limit exceeded. Try again in a minute.")
            dq.append(now)

        if not user or user.get("role") in ("owner", "admin"):
            return None

        cost = 1
        try:
            hold = rt.billing_hook.reserve_tokens(
                user_id=user["id"],
                email=user["email"],
                tokens=cost,
                kind="chat_usage",
                note=f"ravencalc:{op_label}:hold",
                idempotency_key=f"rc:{idem_key}" if idem_key else "",
                allow_partial=False,
            )
        except InsufficientTokensError:
            raise HTTPException(
                status_code=402,
                detail="Insufficient SymonChat tokens (balance: 0). Purchase a token pack to continue.",
            ) from None
        if hold.get("duplicate"):
            raise HTTPException(status_code=409, detail="Duplicate RavenCalc request blocked by idempotency_key.")
        res_id = str(hold["reservation_id"])
        settled_done = False

        def _on_abort(reason: str) -> None:
            nonlocal settled_done
            if settled_done:
                return
            settled_done = True
            try:
                rt.billing_hook.release_reservation(reservation_id=res_id, reason=reason)
            except Exception:
                pass

        def _on_commit() -> dict[str, Any]:
            nonlocal settled_done
            if settled_done:
                return {"billed_tokens": 0}
            settled_done = True
            w = rt.billing_hook.settle_reservation(
                reservation_id=res_id,
                actual_tokens=cost,
                note=f"ravencalc:{op_label}",
            )
            return {"billed_tokens": cost, "remaining_tokens": int(w["balance_tokens"])}

        return {"on_abort": _on_abort, "on_commit": _on_commit}

    return _ravencalc_request_guard


def register_security_middleware(app: FastAPI, rt: Any, allowed_cors_origins: list[str]) -> None:
    """Attach CORS allow-list, CSRF origin guard, Sigils reservation metering, and security headers."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def csrf_same_origin_guard(request: Request, call_next):
        """Block cross-site cookie-authenticated mutations and attach HTTP security headers."""
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            path = request.url.path
            has_cookie = bool(request.cookies.get(SESSION_COOKIE_NAME))
            has_bearer = bool((request.headers.get("authorization") or "").startswith("Bearer "))
            if has_cookie and not has_bearer and path != "/api/billing/webhook":
                sec_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
                if sec_site == "cross-site":
                    return JSONResponse(status_code=403, content={"detail": "Cross-site state mutation blocked."})
                origin = (request.headers.get("origin") or request.headers.get("referer") or "").strip()
                if origin:
                    req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
                    orig_parsed = urlparse(origin)
                    orig_origin = f"{orig_parsed.scheme}://{orig_parsed.netloc}".lower()
                    if orig_parsed.netloc and req_host and orig_parsed.netloc.lower() != req_host and orig_origin not in allowed_cors_origins:
                        return JSONResponse(status_code=403, content={"detail": "Origin mismatch on session-authenticated mutation."})

        sigil_reservation_id = ""
        sigil_cost = 0
        sigil_note = "sigil:render"
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            path = request.url.path
            if path in ("/api/sigils/render", "/api/sigils/from-image", "/api/sigils/from-audio") or path.startswith(("/api/voice/", "/api/live/")):
                caller, is_admin = rt._resolve_chat_or_admin_caller(
                    request,
                    request.headers.get("authorization"),
                    request.cookies.get(SESSION_COOKIE_NAME),
                )
                if caller is None and not is_admin:
                    return JSONResponse(status_code=401, content={"detail": "Authentication required for engine compute endpoints."})
                if not is_admin and not rt._customer_chat_enabled():
                    return JSONResponse(status_code=503, content={"detail": CUSTOMER_CHAT_OFF_MESSAGE})
                if path.startswith("/api/sigils/") and request.method == "POST" and caller is not None and not is_admin:
                    raw_body = await request.body()
                    payload: dict[str, Any] = {}
                    try:
                        parsed = json.loads(raw_body.decode("utf-8", "ignore")) if raw_body else {}
                        if isinstance(parsed, dict):
                            payload = parsed
                    except Exception:
                        payload = {}
                    if path == "/api/sigils/from-image" and str(payload.get("mode") or "cutout").strip().lower() == "cutout":
                        sigil_cost = 25
                        sigil_note = "sigil:cutout"
                    else:
                        try:
                            _sz = int(payload.get("size") or 512)
                            _st = int(payload.get("steps") or 4)
                        except (TypeError, ValueError):
                            _sz, _st = 512, 4
                        sigil_cost = image_token_cost(size=_sz, steps=_st)
                        sigil_note = f"sigil:{path.rsplit('/', 1)[-1]}"
                    try:
                        hold = rt.billing_hook.reserve_tokens(
                            user_id=caller["id"],
                            email=caller["email"],
                            tokens=sigil_cost,
                            kind="image_usage",
                            note=sigil_note,
                            idempotency_key=str(payload.get("idempotency_key") or ""),
                            allow_partial=False,
                        )
                        if hold.get("duplicate"):
                            return JSONResponse(status_code=409, content={"detail": "Duplicate sigil request blocked by idempotency_key."})
                        sigil_reservation_id = str(hold["reservation_id"])
                    except InsufficientTokensError as exc:
                        return JSONResponse(
                            status_code=402,
                            content={"detail": f"At least {sigil_cost} tokens required for Sigils (balance: {exc.balance})."},
                        )

        try:
            resp = await call_next(request)
        except Exception:
            if sigil_reservation_id:
                rt.billing_hook.release_reservation(reservation_id=sigil_reservation_id, reason="sigil_exception")
            raise
        if sigil_reservation_id:
            if resp.status_code < 400:
                rt.billing_hook.settle_reservation(
                    reservation_id=sigil_reservation_id,
                    actual_tokens=sigil_cost,
                    note=sigil_note,
                )
            else:
                rt.billing_hook.release_reservation(reservation_id=sigil_reservation_id, reason=f"sigil_http_{resp.status_code}")

        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.url.path.startswith(("/api/auth/", "/api/billing/", "/api/swarms/")):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp
