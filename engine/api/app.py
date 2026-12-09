#!/usr/bin/env python3
"""
engine/api/app.py — SyMoNeuRaL Headless FastAPI + Uvicorn Server (Port 9100)
=============================================================================
Zero UI code here. Serves strictly over HTTP/REST/SSE so `portal/` and `bridges/`
operate identically whether on this machine or across a network.

Endpoints:
  GET  /health                  - Liveness + active model + MinIO/C++ status
  GET  /v1/models               - OpenAI model list + discovered local checkpoints
  POST /v1/chat/completions     - OpenAI chat completions (stream=true SSE or JSON)
  POST /api/models/load         - Hot-swap active *.pt checkpoint on GPU
  POST /api/teach               - Store taught pair + optional live weight micro-update
  GET  /api/memory              - Search or list persistent taught interactions
  GET  /api/artifacts           - List MinIO bucket artifacts + local checkpoints
  POST /api/artifacts/sync      - Run native MinIO sync (push | pull | verify)
  GET  /api/admin/telemetry     - Private sysadmin GPU/VRAM, advisories, modalities & ports
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_API_DIR = str(Path(__file__).resolve().parent)
if _API_DIR not in sys.path:
    sys.path.insert(0, _API_DIR)

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from hooks.auth_hook import AccessChangedError, AuthAccessHook, SESSION_COOKIE_NAME, SESSION_TTL_SECONDS
from hooks.billing_hook import BillingLedgerHook
from hooks.cpp_hook import cpp_chat_completion, cpp_chat_completion_stream, cpp_health, cpp_models
from hooks.minio_hook import list_artifacts, sync_action
from hooks.model_hook import ModelRuntimeHook
from hooks.teach_hook import TeachMemoryHook
from hooks.telemetry_hook import gpu_telemetry, host_compute_telemetry, read_advisories, scan_stack_ports
from hooks.training_hook import TrainingControlHook


def _read_port() -> int:
    port_file = Path(__file__).resolve().parent / "PORT"
    if port_file.is_file():
        return int(port_file.read_text(encoding="utf-8").strip())
    return 9100


APP_PORT = int(os.environ.get("API_PORT", str(_read_port())))
AUTOLOAD = os.environ.get("SYMON_AUTOLOAD", "1") != "0"
ADMIN_TOKEN = os.environ.get("SYMON_ADMIN_TOKEN", "").strip()
REQUIRE_AUTH_ENV = os.environ.get("SYMON_REQUIRE_AUTH", "0") == "1"
CHAT_DEFAULT_BACKEND = os.environ.get("SYMON_CHAT_DEFAULT_BACKEND", "pytorch").strip().lower() or "pytorch"
CHAT_MODEL_LABEL = os.environ.get("SYMON_CHAT_MODEL_LABEL", "").strip()
CHAT_BUILD_NOTE = os.environ.get("SYMON_CHAT_BUILD_NOTE", "").strip()
GUEST_MAX_TURNS = int(os.environ.get("SYMON_GUEST_MAX_TURNS", "3"))
GUEST_MAX_TOKENS = int(os.environ.get("SYMON_GUEST_MAX_TOKENS", "160"))
GUEST_WINDOW_SECONDS = 24 * 3600
GUEST_COOKIE_NAME = "symon_guest"

_USER_CHAT_LOCKS_GUARD = threading.Lock()
_USER_CHAT_LOCKS: dict[int, threading.Lock] = {}
_GUEST_LOCK = threading.Lock()
_GUEST_USAGE: dict[str, list[float]] = {}


def _guest_client_ip(request: Request) -> str:
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "127.0.0.1")


def _guest_counts(ip: str, guest_id: str | None) -> int:
    cutoff = time.time() - GUEST_WINDOW_SECONDS
    with _GUEST_LOCK:
        ip_ts = [t for t in _GUEST_USAGE.get(f"ip:{ip}", []) if t >= cutoff]
        _GUEST_USAGE[f"ip:{ip}"] = ip_ts
        used = len(ip_ts)
        if guest_id:
            cid_ts = [t for t in _GUEST_USAGE.get(f"cid:{guest_id}", []) if t >= cutoff]
            _GUEST_USAGE[f"cid:{guest_id}"] = cid_ts
            used = max(used, len(cid_ts))
        return used


def _guest_consume_turn(ip: str, guest_id: str) -> tuple[bool, int]:
    now = time.time()
    cutoff = now - GUEST_WINDOW_SECONDS
    with _GUEST_LOCK:
        ip_key = f"ip:{ip}"
        cid_key = f"cid:{guest_id}"
        ip_ts = [t for t in _GUEST_USAGE.get(ip_key, []) if t >= cutoff]
        cid_ts = [t for t in _GUEST_USAGE.get(cid_key, []) if t >= cutoff]
        used = max(len(ip_ts), len(cid_ts))
        if used >= GUEST_MAX_TURNS:
            _GUEST_USAGE[ip_key] = ip_ts
            _GUEST_USAGE[cid_key] = cid_ts
            return False, 0
        ip_ts.append(now)
        cid_ts.append(now)
        _GUEST_USAGE[ip_key] = ip_ts
        _GUEST_USAGE[cid_key] = cid_ts
        return True, max(0, GUEST_MAX_TURNS - max(len(ip_ts), len(cid_ts)))


def _get_user_chat_lock(user_id: int) -> threading.Lock:
    with _USER_CHAT_LOCKS_GUARD:
        lock = _USER_CHAT_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _USER_CHAT_LOCKS[user_id] = lock
        return lock


def _active_chat_meta() -> dict[str, str]:
    backend = CHAT_DEFAULT_BACKEND if CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
    if CHAT_MODEL_LABEL:
        label = CHAT_MODEL_LABEL
    elif backend == "cpp":
        models = (cpp_models().get("data") or [])
        label = str(models[0].get("id")) if models and models[0].get("id") else "C++ GGUF Model"
    else:
        label = str(model_hook.model_id or "Symon 322M")
    note = CHAT_BUILD_NOTE or (
        f"{label} · Local C++ inference" if backend == "cpp" else f"{label} · Training build"
    )
    return {
        "active_backend": backend,
        "active_model_label": label,
        "build_note": note,
    }

model_hook = ModelRuntimeHook(autoload=AUTOLOAD)
teach_hook = TeachMemoryHook()
training_hook = TrainingControlHook()
auth_hook = AuthAccessHook()
billing_hook = BillingLedgerHook()


def _is_remote_host(request: Request) -> bool:
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].strip().lower()
    return bool(host) and host not in ("127.0.0.1", "localhost", "::1")


def _extract_session_user(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any] | None:
    token = symon_session or request.cookies.get(SESSION_COOKIE_NAME)
    return auth_hook.get_session_user(token)


def require_logged_in_user(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    user = _extract_session_user(request, symon_session)
    if not user:
        raise HTTPException(status_code=401, detail="Login required.")
    return user


def require_logged_in_admin(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    user = _extract_session_user(request, symon_session)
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
    """
    Accepts either:
      1. A valid logged-in owner/admin session cookie (symon_session), OR
      2. A valid DB-backed Bearer token assigned to an owner/admin (scope='symontraining'/'admin'), OR
      3. The optional SYMON_ADMIN_TOKEN env var.
    Commercial customers are strictly rejected (403) from SymonTraining/admin controls.
    """
    user = _extract_session_user(request, symon_session)
    if user is not None:
        if user["role"] in ("owner", "admin"):
            return
        raise HTTPException(status_code=403, detail="SymonTraining and admin controls are restricted to owners/admins.")

    if authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if ADMIN_TOKEN and provided == ADMIN_TOKEN:
            return
        if auth_hook.verify_api_token(provided, required_scope="symontraining") is not None:
            return
        raise HTTPException(status_code=403, detail="Invalid or revoked Bearer token.")

    if REQUIRE_AUTH_ENV or ADMIN_TOKEN or _is_remote_host(request):
        raise HTTPException(status_code=401, detail="Owner/Admin authentication required.")

app = FastAPI(
    title="SyMoNeuRaL Engine API",
    version="1.0.0",
    description="Headless local AI inference, live teaching, MinIO artifacts & sysadmin telemetry.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage]
    max_tokens: int = Field(default=160, ge=1, le=1024)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.05, le=1.0)
    stream: bool = False
    backend: str | None = Field(default=None, description="pytorch | cpp (defaults to SYMON_CHAT_DEFAULT_BACKEND)")


class LoadModelRequest(BaseModel):
    checkpoint: str


class TeachRequest(BaseModel):
    prompt: str
    desired_response: str
    model_reply: str = ""
    source: str = "portal"
    tags: str = ""
    apply_update: bool = False
    lr: float = Field(default=2e-5, gt=0.0, le=1e-2)
    steps: int = Field(default=2, ge=1, le=8)


class SyncRequest(BaseModel):
    action: str = Field(description="push | pull | verify | list")


class StartTrainingJobRequest(BaseModel):
    job_id: str
    unload_serving_model: bool = True
    confirm_long_run: bool = False


class LoginRequest(BaseModel):
    email: str
    password: str


class SetupPasswordRequest(BaseModel):
    token: str
    new_password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class CreateUserRequest(BaseModel):
    email: str
    role: str = "member"
    password: str | None = None


class UpdateUserRequest(BaseModel):
    role: str | None = None
    active: bool | None = None


class CreateRouteRequest(BaseModel):
    slug: str
    name: str
    target_url: str = ""
    is_public: bool = False
    description: str = ""


class UpdateRouteRequest(BaseModel):
    name: str | None = None
    target_url: str | None = None
    is_public: bool | None = None
    description: str | None = None


class SetAccessRequest(BaseModel):
    user_id: int
    route_id: int
    allowed: bool


class RouteAccessChange(BaseModel):
    route_id: int
    allowed: bool
    expected_allowed: bool


class ApplyRouteAccessRequest(BaseModel):
    user_id: int
    changes: list[RouteAccessChange] = Field(min_length=1, max_length=100)


class RegisterRequest(BaseModel):
    email: str
    password: str


class CreateApiTokenRequest(BaseModel):
    user_id: int
    label: str = "symontraining-control"
    scope: str = "symontraining"


class CheckoutRequest(BaseModel):
    pack_id: str = Field(description="starter | pro | power")


class VerifyCheckoutRequest(BaseModel):
    session_id: str = Field(min_length=6, max_length=200)


class AdminGrantTokensRequest(BaseModel):
    user_id: int
    tokens: int = Field(gt=0, le=50_000_000)
    note: str = "Admin complimentary grant"


def _format_messages(messages: list[ChatMessage]) -> str:
    parts = [f"{m.role.title()}: {m.content}" for m in messages]
    return "\n".join(parts) + "\nAssistant:"


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "engine/api",
        "port": APP_PORT,
        "model": model_hook.status(),
        "cpp": cpp_health(),
        "memory_count": teach_hook.count(),
    }


@app.get("/v1/models")
def list_models() -> dict[str, Any]:
    local_ckpts = model_hook.discover_local_checkpoints()
    data = [
        {
            "id": c["id"],
            "object": "model",
            "path": c["path"],
            "rel_path": c["rel_path"],
            "size_mb": c["size_mb"],
            "active": c["active"],
        }
        for c in local_ckpts
    ]
    return {
        "object": "list",
        "active_model": model_hook.model_id,
        "data": data,
    }


@app.get("/api/auth/status")
def auth_status(
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    user = _extract_session_user(request, symon_session)
    token_ok = False
    if ADMIN_TOKEN and authorization and authorization.startswith("Bearer "):
        token_ok = authorization.removeprefix("Bearer ").strip() == ADMIN_TOKEN
    enforced = bool(REQUIRE_AUTH_ENV or ADMIN_TOKEN or _is_remote_host(request))
    return {
        "auth_required": enforced,
        "token_enabled": bool(ADMIN_TOKEN),
        "authorized": bool(user is not None or token_ok or not enforced),
        "authenticated": user is not None,
        "user": user,
    }


@app.post("/api/auth/login")
def auth_login(req: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    try:
        raw_token, user = auth_hook.authenticate_and_create_session(
            req.email,
            req.password,
            user_agent=request.headers.get("user-agent", ""),
            ip_addr=request.headers.get("x-forwarded-for") or (request.client.host if request.client else ""),
        )
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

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


@app.post("/api/auth/register")
def auth_register(req: RegisterRequest, request: Request, response: Response) -> dict[str, Any]:
    """Public commercial customer signup (0 starter tokens, redirected straight to /symonchat/)."""
    try:
        raw_token, user = auth_hook.register_customer(
            req.email,
            req.password,
            user_agent=request.headers.get("user-agent", ""),
            ip_addr=request.headers.get("x-forwarded-for") or (request.client.host if request.client else ""),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    billing_hook.get_wallet(user["id"], user["email"])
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


@app.post("/api/auth/logout")
def auth_logout(
    request: Request,
    response: Response,
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    token = symon_session or request.cookies.get(SESSION_COOKIE_NAME)
    auth_hook.revoke_session_token(token)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any]:
    user = _extract_session_user(request, symon_session)
    return {"authenticated": user is not None, "user": user}


@app.get("/api/auth/check")
def auth_check(
    request: Request,
    route: str = Query(default=""),
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    """Server-side route permission check (also compatible with Caddy forward_auth via X-Forwarded-Uri)."""
    target_route = route.strip() or request.headers.get("x-forwarded-uri", "/").split("?")[0]
    user = _extract_session_user(request, symon_session)
    res = auth_hook.check_route_access(target_route, user)
    if not res["allowed"]:
        raise HTTPException(status_code=int(res.get("status", 401)), detail=res["reason"])
    return {"ok": True, **res, "email": user["email"] if user else None}


@app.post("/api/auth/setup-password")
def auth_setup_password(req: SetupPasswordRequest) -> dict[str, Any]:
    try:
        res = auth_hook.consume_invite_and_set_password(req.token, req.new_password)
        return {"ok": True, **res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/auth/change-password")
def auth_change_password(
    req: ChangePasswordRequest,
    user: dict[str, Any] = Depends(require_logged_in_user),
) -> dict[str, Any]:
    try:
        auth_hook.change_own_password(user["id"], req.current_password, req.new_password)
        return {"ok": True}
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Administration Console Endpoints (ALWAYS require owner/admin login) ---
@app.get("/api/admin/users")
def admin_list_users(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, "users": auth_hook.list_users()}


@app.post("/api/admin/users")
def admin_create_user(
    req: CreateUserRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        user = auth_hook.create_user(req.email, role=req.role, password=req.password)
        return {"ok": True, "user": user}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/admin/users/{user_id}")
def admin_update_user(
    user_id: int,
    req: UpdateUserRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        user = auth_hook.update_user(user_id, role=req.role, active=req.active)
        return {"ok": True, "user": user}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/users/{user_id}/invite")
def admin_create_invite(
    user_id: int,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        inv = auth_hook.create_invite_token(user_id)
        return {"ok": True, "invite": inv}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/admin/routes")
def admin_list_routes(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, "routes": auth_hook.list_routes()}


@app.post("/api/admin/routes")
def admin_create_route(
    req: CreateRouteRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        route = auth_hook.create_route(
            slug=req.slug,
            name=req.name,
            target_url=req.target_url,
            is_public=req.is_public,
            description=req.description,
        )
        return {"ok": True, "route": route}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/admin/routes/{route_id}")
def admin_update_route(
    route_id: int,
    req: UpdateRouteRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        route = auth_hook.update_route(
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


@app.delete("/api/admin/routes/{route_id}")
def admin_delete_route(
    route_id: int,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        auth_hook.delete_route(route_id)
        return {"ok": True}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/admin/access")
def admin_set_access(
    req: SetAccessRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        res = auth_hook.set_user_route_access(req.user_id, req.route_id, req.allowed)
        return {"ok": True, **res}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/admin/access/apply")
def admin_apply_access(
    req: ApplyRouteAccessRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        user = auth_hook.apply_user_route_access(req.user_id, [change.model_dump() for change in req.changes])
        return {"ok": True, "user": user}
    except AccessChangedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/sessions")
def admin_list_sessions(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, "sessions": auth_hook.list_sessions()}


@app.delete("/api/admin/sessions/{session_id}")
def admin_revoke_session(
    session_id: int,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    return {"ok": True, "revoked": auth_hook.revoke_session_by_id(session_id)}


# --- Scoped Bearer API Tokens (Owner/Admin -> SymonTraining Control) ---
@app.get("/api/admin/tokens")
def admin_list_tokens(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, "tokens": auth_hook.list_api_tokens()}


@app.post("/api/admin/tokens")
def admin_create_token(
    req: CreateApiTokenRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    try:
        tok = auth_hook.create_api_token(req.user_id, label=req.label, scope=req.scope)
        return {"ok": True, "token": tok}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/admin/tokens/{token_id}")
def admin_revoke_token(
    token_id: int,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    return {"ok": True, "revoked": auth_hook.revoke_api_token(token_id)}


# --- Commercial Stripe Billing & Token Wallet Endpoints ---
@app.get("/api/billing/packs")
def billing_packs() -> dict[str, Any]:
    return {"ok": True, "stripe": billing_hook.stripe_status(), "packs": billing_hook.list_packs()}


@app.get("/api/billing/balance")
def billing_balance(user: dict[str, Any] = Depends(require_logged_in_user)) -> dict[str, Any]:
    unlimited = user["role"] in ("owner", "admin")
    wallet = billing_hook.get_wallet(user["id"], user["email"])
    return {
        "ok": True,
        "unlimited": unlimited,
        "role": user["role"],
        "email": user["email"],
        "balance_tokens": wallet["balance_tokens"],
        "lifetime_purchased": wallet["lifetime_purchased"],
        "lifetime_spent": wallet["lifetime_spent"],
        "ledger": billing_hook.get_ledger(user_id=user["id"], limit=30),
        **_active_chat_meta(),
    }


@app.post("/api/billing/verify-session")
def billing_verify_session(
    req: VerifyCheckoutRequest,
    user: dict[str, Any] = Depends(require_logged_in_user),
) -> dict[str, Any]:
    try:
        res = billing_hook.verify_and_fulfill_session(req.session_id, expected_user_id=user["id"])
        return {
            **res,
            "ledger": billing_hook.get_ledger(user_id=user["id"], limit=30),
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/billing/checkout")
def billing_checkout(
    req: CheckoutRequest,
    request: Request,
    user: dict[str, Any] = Depends(require_logged_in_user),
) -> dict[str, Any]:
    # Pin the Stripe-returned success/cancel URL to an allow-listed origin.
    # SYMON_PUBLIC_ORIGINS is a comma-separated allow-list like
    # "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000".
    # Falling back to the client-sent Host header made success_url an open
    # redirect at the Stripe boundary (an attacker with `Host: evil.example`
    # could issue a Checkout session whose post-pay redirect lands on their
    # origin). Now we reject any proto/host combination not on the allow-list.
    _allow = [o.strip().rstrip("/") for o in os.environ.get(
        "SYMON_PUBLIC_ORIGINS",
        "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000",
    ).split(",") if o.strip()]
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "127.0.0.1:8000").split(",")[0].strip()
    candidate = f"{proto}://{host}".rstrip("/")
    if candidate not in _allow:
        # Choose the first HTTPS allow-listed origin (production), or the first
        # entry if no HTTPS one exists. Never accept the client's Host blindly.
        origin = next((o for o in _allow if o.startswith("https://")), _allow[0] if _allow else "https://symoneural.com")
    else:
        origin = candidate
    try:
        session = billing_hook.create_checkout_session(
            user_id=user["id"],
            email=user["email"],
            pack_id=req.pack_id,
            success_url=f"{origin}/symonchat/?checkout=success",
            cancel_url=f"{origin}/symonchat/?checkout=cancelled",
        )
        return {"ok": True, **session}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/billing/webhook")
async def billing_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
) -> dict[str, Any]:
    payload = await request.body()
    try:
        return billing_hook.process_webhook_event(payload, stripe_signature)
    except PermissionError as exc:
        # Signature verification failure is semantically an auth error, so 401
        # is a better status than 400. Stripe's retry behaviour is defined by
        # Stripe and may change across accounts/versions — don't claim a
        # particular retry outcome here; keep this change scoped to status-code
        # correctness and let Stripe decide what to retry.
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _classify_minio_artifact(key: str) -> tuple[str, str, str]:
    """Return (track_label, category, filename) using bucket-relative key only (never host paths)."""
    clean = str(key or "").lstrip("/")
    parts = [p for p in clean.split("/") if p]
    filename = parts[-1] if parts else clean
    low = filename.lower()

    if low.endswith(".gguf"):
        category = "gguf_export"
    elif low.endswith(".safetensors") or low == "pytorch_model.bin":
        category = "hf_export"
    elif low.endswith(".bin"):
        category = "dataset_shard"
    elif low == "sft_cache.pt":
        category = "cache"
    elif low.endswith(".pt"):
        category = "checkpoint"
    else:
        category = "artifact"

    if len(parts) >= 5 and parts[0] == "learn_by_interaction" and parts[1] == "sft_chat_322m" and parts[2] == "runs":
        run_group = "/".join(parts[3:5]) if len(parts) >= 6 else parts[3]
        track = f"sft_chat_322m · {run_group}"
    elif len(parts) >= 2 and parts[0] == "learn_by_interaction" and parts[1] == "checkpoints":
        track = "learn_by_interaction · live-teach"
    elif len(parts) >= 2:
        track = f"{parts[0]}/{parts[1]}"
    else:
        track = parts[0] if parts else "root"

    return track, category, filename


@app.get("/api/admin/minio/checkpoints")
def admin_list_minio_checkpoints(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    """Same-origin, strictly admin-session-gated read-only MinIO checkpoint browser payload.
    Never exposes loopback URLs, raw S3/console addresses, private host paths, or credentials.
    """
    raw = list_artifacts()
    raw_bucket = str(raw.get("bucket") or "symon-model-training")
    bucket_name = raw_bucket.split("/", 1)[-1] if "/" in raw_bucket else raw_bucket

    if not raw.get("ok"):
        return {
            "ok": False,
            "read_only": True,
            "bucket": bucket_name,
            "count": 0,
            "total_bytes": 0,
            "total_gib": 0.0,
            "tracks": [],
            "items": [],
            "error": "Checkpoint storage is currently unavailable.",
        }

    items: list[dict[str, Any]] = []
    track_stats: dict[str, dict[str, Any]] = {}
    total_bytes = 0

    for entry in raw.get("items") or []:
        key = str(entry.get("key") or "").lstrip("/")
        if not key or ".." in key.split("/"):
            continue
        size_bytes = int(entry.get("size_bytes") or 0)
        total_bytes += size_bytes
        track, category, filename = _classify_minio_artifact(key)
        item = {
            "key": key,
            "filename": filename,
            "track": track,
            "category": category,
            "size_bytes": size_bytes,
            "size_mb": round(size_bytes / (1024**2), 2),
            "last_modified": str(entry.get("last_modified") or ""),
        }
        items.append(item)
        ts = track_stats.setdefault(track, {"track": track, "count": 0, "total_bytes": 0})
        ts["count"] += 1
        ts["total_bytes"] += size_bytes

    items.sort(key=lambda x: (x["track"], x["key"]))
    tracks = [
        {
            "track": t["track"],
            "count": t["count"],
            "total_bytes": t["total_bytes"],
            "total_gib": round(t["total_bytes"] / (1024**3), 2),
        }
        for t in sorted(track_stats.values(), key=lambda x: x["track"])
    ]
    return {
        "ok": True,
        "read_only": True,
        "bucket": bucket_name,
        "count": len(items),
        "total_bytes": total_bytes,
        "total_gib": round(total_bytes / (1024**3), 2),
        "tracks": tracks,
        "items": items,
    }


@app.get("/api/admin/billing/summary")
def admin_billing_summary(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, **billing_hook.admin_summary()}


@app.post("/api/admin/billing/grant")
def admin_billing_grant(
    req: AdminGrantTokensRequest,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    users = {u["id"]: u for u in auth_hook.list_users()}
    if req.user_id not in users:
        raise HTTPException(status_code=404, detail=f"User not found: {req.user_id}")
    target = users[req.user_id]
    wallet = billing_hook.credit_tokens(
        user_id=target["id"],
        email=target["email"],
        tokens=req.tokens,
        kind="admin_grant",
        note=req.note,
    )
    return {"ok": True, "wallet": wallet}


@app.post("/api/models/load", dependencies=[Depends(require_admin_auth)])
def load_model(req: LoadModelRequest) -> dict[str, Any]:
    try:
        status = model_hook.load_checkpoint(req.checkpoint)
        return {"ok": True, "model": status}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/models/unload", dependencies=[Depends(require_admin_auth)])
def unload_model() -> dict[str, Any]:
    return {"ok": True, "model": model_hook.unload_checkpoint()}


@app.get("/api/chat/guest-status")
def chat_guest_status(
    request: Request,
    symon_guest: str | None = Cookie(default=None),
) -> dict[str, Any]:
    ip = _guest_client_ip(request)
    used = _guest_counts(ip, symon_guest)
    return {
        "ok": True,
        "limit": GUEST_MAX_TURNS,
        "used": used,
        "remaining": max(0, GUEST_MAX_TURNS - used),
        "max_tokens": GUEST_MAX_TOKENS,
        **_active_chat_meta(),
    }


@app.post("/api/chat/guest")
def chat_guest(
    req: ChatCompletionRequest,
    request: Request,
    symon_guest: str | None = Cookie(default=None),
):
    """Limited free trial chat for unauthenticated landing visitors (3 turns / 24h, capped tokens)."""
    ip = _guest_client_ip(request)
    guest_id = (symon_guest or "").strip() or uuid.uuid4().hex
    allowed, remaining = _guest_consume_turn(ip, guest_id)
    if not allowed:
        raise HTTPException(
            status_code=402,
            detail=f"You have used all {GUEST_MAX_TURNS} free guest messages. Sign in or create an account to continue.",
        )

    capped_msgs = [
        {"role": m.role, "content": (m.content or "")[:800]}
        for m in req.messages[-4:]
        if m.role in ("user", "assistant", "system")
    ]
    if not capped_msgs:
        raise HTTPException(status_code=400, detail="At least one message is required.")

    capped_tokens = min(max(16, int(req.max_tokens or GUEST_MAX_TOKENS)), GUEST_MAX_TOKENS)
    active_meta = _active_chat_meta()
    backend = (req.backend or CHAT_DEFAULT_BACKEND or "pytorch").strip().lower()
    is_https = (request.headers.get("x-forwarded-proto") or request.url.scheme).lower() == "https"

    if backend == "cpp":
        cpp_label = active_meta["active_model_label"]
        payload = {
            "messages": capped_msgs,
            "max_tokens": capped_tokens,
            "temperature": min(max(float(req.temperature or 0.7), 0.0), 1.2),
            "stream": True,
        }
        try:
            raw_stream = cpp_chat_completion_stream(payload)
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"engine/cpp unavailable: {exc}") from exc

        def guest_sse():
            t0 = time.perf_counter()
            gen_chunks = 0
            for raw_line in raw_stream:
                text_line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, (bytes, bytearray)) else str(raw_line)
                stripped = text_line.strip()
                if not stripped or not stripped.startswith("data:"):
                    continue
                payload_str = stripped[5:].strip()
                if payload_str == "[DONE]":
                    elapsed = max(time.perf_counter() - t0, 1e-3)
                    meta_chunk = {
                        "id": f"guest-{uuid.uuid4().hex[:10]}",
                        "object": "chat.completion.chunk",
                        "created": int(time.time()),
                        "model": cpp_label,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        "usage": {
                            "total_tokens": max(1, gen_chunks),
                            "tok_per_sec": round(max(1, gen_chunks) / elapsed, 1),
                            "guest_remaining": remaining,
                        },
                    }
                    yield f"data: {json.dumps(meta_chunk)}\n\n"
                    yield "data: [DONE]\n\n"
                    continue
                try:
                    chunk = json.loads(payload_str)
                except json.JSONDecodeError:
                    continue
                if chunk.get("model"):
                    chunk["model"] = cpp_label
                delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                if delta:
                    gen_chunks += 1
                if chunk.get("usage"):
                    chunk["usage"]["guest_remaining"] = remaining
                yield f"data: {json.dumps(chunk)}\n\n"

        resp = StreamingResponse(guest_sse(), media_type="text/event-stream")
        resp.set_cookie(
            key=GUEST_COOKIE_NAME,
            value=guest_id,
            max_age=GUEST_WINDOW_SECONDS,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        return resp

    if model_hook.model is None:
        raise HTTPException(status_code=503, detail="No model loaded.")

    prompt_text = "\n".join(f"{m['role'].title()}: {m['content']}" for m in capped_msgs) + "\nAssistant:"
    req_id = f"guest-{uuid.uuid4().hex[:10]}"

    def pt_guest_sse():
        for ev in model_hook.generate_stream(prompt_text, max_tokens=capped_tokens, temperature=req.temperature, top_p=req.top_p):
            if ev["type"] == "delta":
                yield f"data: {json.dumps({'id': req_id, 'choices': [{'index': 0, 'delta': {'content': ev['text']}, 'finish_reason': None}]})}\n\n"
            elif ev["type"] == "done":
                tot = ev["prompt_tokens"] + ev["completion_tokens"]
                yield f"data: {json.dumps({'id': req_id, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}], 'usage': {'total_tokens': tot, 'tok_per_sec': ev.get('tok_per_sec', 0), 'guest_remaining': remaining}})}\n\n"
        yield "data: [DONE]\n\n"

    resp = StreamingResponse(pt_guest_sse(), media_type="text/event-stream")
    resp.set_cookie(
        key=GUEST_COOKIE_NAME,
        value=guest_id,
        max_age=GUEST_WINDOW_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )
    return resp


@app.post("/v1/chat/completions")
def chat_completions(
    req: ChatCompletionRequest,
    request: Request,
    symon_session: str | None = Cookie(default=None),
):
    # Commercial token metering: owners/admins chat unlimited for testing; customers must have >0 tokens.
    # Serialize concurrent requests per metered customer so two low-balance requests cannot double-spend.
    user = _extract_session_user(request, symon_session)
    meter_user: dict[str, Any] | None = None
    user_lock: threading.Lock | None = None
    if user is None:
        if REQUIRE_AUTH_ENV or _is_remote_host(request):
            raise HTTPException(status_code=401, detail="Please sign in at /symonchat/ to chat with Symon.")
    elif user["role"] not in ("owner", "admin"):
        user_lock = _get_user_chat_lock(int(user["id"]))
        user_lock.acquire()
        try:
            bal = billing_hook.get_balance(user["id"], user["email"])
            if bal <= 0:
                raise HTTPException(
                    status_code=402,
                    detail="Insufficient SymonChat tokens (balance: 0). Purchase a token pack to continue.",
                )
            meter_user = user
        except Exception:
            user_lock.release()
            raise

    backend = (req.backend or CHAT_DEFAULT_BACKEND or "pytorch").strip().lower()
    prompt_text = _format_messages(req.messages)
    prompt_est = max(1, len(prompt_text) // 4)
    active_meta = _active_chat_meta()

    def _release_lock() -> None:
        if user_lock is not None and user_lock.locked():
            user_lock.release()

    if backend == "cpp":
        cpp_label = active_meta["active_model_label"]
        if req.stream:
            try:
                raw_stream = cpp_chat_completion_stream(req.model_dump())
            except Exception as exc:
                _release_lock()
                raise HTTPException(status_code=503, detail=f"engine/cpp unavailable: {exc}") from exc

            def cpp_event_stream():
                debited = False
                generated_chunks = 0
                generated_chars = 0
                reported_usage: dict[str, Any] | None = None
                last_model_id = cpp_label
                stream_t0 = time.perf_counter()

                def _record_debit(total_tok: int, note_model: str) -> int | None:
                    nonlocal debited
                    if debited or meter_user is None:
                        return None
                    w = billing_hook.deduct_tokens(
                        user_id=meter_user["id"],
                        email=meter_user["email"],
                        tokens=max(1, int(total_tok)),
                        note=f"stream:{note_model}",
                    )
                    debited = True
                    return int(w["balance_tokens"])

                try:
                    for raw_line in raw_stream:
                        text_line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, (bytes, bytearray)) else str(raw_line)
                        stripped = text_line.strip()
                        if not stripped:
                            continue
                        if not stripped.startswith("data:"):
                            yield f"{stripped}\n\n"
                            continue
                        payload_str = stripped[5:].strip()
                        if payload_str == "[DONE]":
                            if not debited and (generated_chunks > 0 or reported_usage is not None):
                                u = reported_usage or {}
                                p_tok = int(u.get("prompt_tokens") or prompt_est)
                                c_tok = int(u.get("completion_tokens") or max(1, generated_chunks, generated_chars // 4))
                                tot = int(u.get("total_tokens") or (p_tok + c_tok))
                                elapsed = max(time.perf_counter() - stream_t0, 1e-3)
                                tps = round(c_tok / elapsed, 1)
                                rem = _record_debit(tot, last_model_id)
                                usage_out: dict[str, Any] = {
                                    "prompt_tokens": p_tok,
                                    "completion_tokens": c_tok,
                                    "total_tokens": tot,
                                    "tok_per_sec": tps,
                                }
                                if rem is not None:
                                    usage_out["remaining_tokens"] = rem
                                synthetic = {
                                    "id": f"chatcmpl-{uuid.uuid4().hex[:12]}",
                                    "object": "chat.completion.chunk",
                                    "created": int(time.time()),
                                    "model": last_model_id,
                                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                                    "usage": usage_out,
                                }
                                yield f"data: {json.dumps(synthetic)}\n\n"
                            yield "data: [DONE]\n\n"
                            continue
                        try:
                            chunk = json.loads(payload_str)
                        except json.JSONDecodeError:
                            yield f"data: {payload_str}\n\n"
                            continue

                        if chunk.get("model"):
                            last_model_id = cpp_label
                            chunk["model"] = cpp_label
                        choices = chunk.get("choices") or []
                        if choices:
                            delta = choices[0].get("delta") or {}
                            txt = delta.get("content") or ""
                            if txt:
                                generated_chunks += 1
                                generated_chars += len(txt)
                        if chunk.get("usage"):
                            reported_usage = dict(chunk["usage"])
                            p_tok = int(reported_usage.get("prompt_tokens") or prompt_est)
                            c_tok = int(reported_usage.get("completion_tokens") or max(1, generated_chunks, generated_chars // 4))
                            tot = int(reported_usage.get("total_tokens") or (p_tok + c_tok))
                            elapsed = max(time.perf_counter() - stream_t0, 1e-3)
                            reported_usage["prompt_tokens"] = p_tok
                            reported_usage["completion_tokens"] = c_tok
                            reported_usage["total_tokens"] = tot
                            reported_usage.setdefault("tok_per_sec", round(c_tok / elapsed, 1))
                            rem = _record_debit(tot, last_model_id)
                            if rem is not None:
                                reported_usage["remaining_tokens"] = rem
                            chunk["usage"] = reported_usage
                        yield f"data: {json.dumps(chunk)}\n\n"
                finally:
                    # Enforce single debit on partial/aborted streams when output was already delivered
                    if not debited and meter_user is not None and generated_chunks > 0:
                        est_comp = max(1, generated_chunks, generated_chars // 4)
                        _record_debit(prompt_est + est_comp, f"{last_model_id}:partial")
                    _release_lock()

            return StreamingResponse(cpp_event_stream(), media_type="text/event-stream")

        try:
            res = cpp_chat_completion(req.model_dump())
            u = res.get("usage") or {}
            p_tok = int(u.get("prompt_tokens") or prompt_est)
            reply_txt = ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            c_tok = int(u.get("completion_tokens") or max(1, len(reply_txt) // 4))
            tot = int(u.get("total_tokens") or (p_tok + c_tok))
            usage_out = {**u, "prompt_tokens": p_tok, "completion_tokens": c_tok, "total_tokens": tot}
            if meter_user is not None:
                w = billing_hook.deduct_tokens(
                    user_id=meter_user["id"],
                    email=meter_user["email"],
                    tokens=tot,
                    note=f"chat:{cpp_label}",
                )
                usage_out["remaining_tokens"] = w["balance_tokens"]
            res["model"] = cpp_label
            res["usage"] = usage_out
            return res
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"engine/cpp unavailable: {exc}") from exc
        finally:
            _release_lock()

    if model_hook.model is None:
        _release_lock()
        raise HTTPException(status_code=503, detail="No PyTorch checkpoint loaded. Call POST /api/models/load first.")

    prompt = prompt_text
    req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    model_id = model_hook.model_id

    if req.stream:
        def event_stream():
            debited = False
            generated_chunks = 0
            try:
                for ev in model_hook.generate_stream(
                    prompt,
                    max_tokens=req.max_tokens,
                    temperature=req.temperature,
                    top_p=req.top_p,
                ):
                    if ev["type"] == "delta":
                        generated_chunks += 1
                        chunk = {
                            "id": req_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_id,
                            "choices": [{"index": 0, "delta": {"content": ev["text"]}, "finish_reason": None}],
                        }
                        yield f"data: {json.dumps(chunk)}\n\n"
                    elif ev["type"] == "done":
                        total_tok = ev["prompt_tokens"] + ev["completion_tokens"]
                        usage_obj: dict[str, Any] = {
                            "prompt_tokens": ev["prompt_tokens"],
                            "completion_tokens": ev["completion_tokens"],
                            "total_tokens": total_tok,
                            "tok_per_sec": ev["tok_per_sec"],
                        }
                        if meter_user is not None and not debited:
                            w = billing_hook.deduct_tokens(
                                user_id=meter_user["id"],
                                email=meter_user["email"],
                                tokens=total_tok,
                                note=f"stream:{model_id}",
                            )
                            debited = True
                            usage_obj["remaining_tokens"] = w["balance_tokens"]
                        final_chunk = {
                            "id": req_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_id,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                            "usage": usage_obj,
                        }
                        yield f"data: {json.dumps(final_chunk)}\n\n"
                        yield "data: [DONE]\n\n"
            finally:
                if not debited and meter_user is not None and generated_chunks > 0:
                    billing_hook.deduct_tokens(
                        user_id=meter_user["id"],
                        email=meter_user["email"],
                        tokens=prompt_est + generated_chunks,
                        note=f"stream:{model_id}:partial",
                    )
                    debited = True
                _release_lock()

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    try:
        res = model_hook.generate(
            prompt,
            max_tokens=req.max_tokens,
            temperature=req.temperature,
            top_p=req.top_p,
        )
        total_tok = res["prompt_tokens"] + res["completion_tokens"]
        usage_obj = {
            "prompt_tokens": res["prompt_tokens"],
            "completion_tokens": res["completion_tokens"],
            "total_tokens": total_tok,
            "tok_per_sec": res["tok_per_sec"],
        }
        if meter_user is not None:
            w = billing_hook.deduct_tokens(
                user_id=meter_user["id"],
                email=meter_user["email"],
                tokens=total_tok,
                note=f"chat:{model_id}",
            )
            usage_obj["remaining_tokens"] = w["balance_tokens"]
    finally:
        _release_lock()

    return {
        "id": req_id,
        "object": "chat.completion",
        "created": created,
        "model": model_id,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": res["text"].strip()},
                "finish_reason": "stop",
            }
        ],
        "usage": usage_obj,
    }


@app.post("/api/teach", dependencies=[Depends(require_admin_auth)])
def teach_correction(req: TeachRequest) -> dict[str, Any]:
    loss_before: float | None = None
    loss_after: float | None = None
    update_info: dict[str, Any] | None = None

    if req.apply_update:
        if model_hook.model is None:
            raise HTTPException(status_code=503, detail="Cannot apply live update: no checkpoint loaded.")
        try:
            update_info = model_hook.live_micro_update(
                req.prompt, req.desired_response, lr=req.lr, steps=req.steps
            )
            loss_before = update_info["loss_before"]
            loss_after = update_info["loss_after"]
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    saved = teach_hook.record_interaction(
        prompt=req.prompt,
        desired_response=req.desired_response,
        model_reply=req.model_reply,
        source=req.source,
        tags=req.tags,
        applied_update=req.apply_update,
        loss_before=loss_before,
        loss_after=loss_after,
    )
    return {"ok": True, "record": saved, "update": update_info}


@app.get("/api/memory", dependencies=[Depends(require_admin_auth)])
def get_memory(q: str = Query(default=""), limit: int = Query(default=25, ge=1, le=200)) -> dict[str, Any]:
    rows = teach_hook.search(query=q, limit=limit)
    return {"query": q, "count": len(rows), "total": teach_hook.count(), "items": rows}


@app.get("/api/artifacts", dependencies=[Depends(require_admin_auth)])
def get_artifacts() -> dict[str, Any]:
    return {
        "minio": list_artifacts(),
        "local_checkpoints": model_hook.discover_local_checkpoints(),
    }


@app.post("/api/artifacts/sync", dependencies=[Depends(require_admin_auth)])
def post_artifacts_sync(req: SyncRequest) -> dict[str, Any]:
    try:
        return sync_action(req.action)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- SymonTraining Remote Web Control Endpoints ---
@app.get("/api/training/overview", dependencies=[Depends(require_admin_auth)])
def training_overview() -> dict[str, Any]:
    return {
        "ok": True,
        "auth_required": bool(ADMIN_TOKEN),
        "model": model_hook.status(),
        "gpu": gpu_telemetry(),
        "host": host_compute_telemetry(),
        "live_metrics": training_hook.active_or_latest_metrics(),
        **training_hook.overview(),
    }


@app.get("/api/training/metrics", dependencies=[Depends(require_admin_auth)])
def training_live_metrics() -> dict[str, Any]:
    """Fast 2-second polling endpoint for full compute metrics + active training counters."""
    return {
        "ok": True,
        "gpu": gpu_telemetry(),
        "host": host_compute_telemetry(),
        "model": model_hook.status(),
        "cpp": cpp_health(),
        "live_metrics": training_hook.active_or_latest_metrics(),
    }


@app.get("/api/training/jobs", dependencies=[Depends(require_admin_auth)])
def training_jobs(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    return {"ok": True, "jobs": training_hook.list_jobs(limit=limit)}


@app.post("/api/training/jobs", dependencies=[Depends(require_admin_auth)])
def start_training_job(req: StartTrainingJobRequest) -> dict[str, Any]:
    try:
        before_gpu = model_hook.unload_checkpoint if req.unload_serving_model else None
        job = training_hook.start_job(
            req.job_id,
            confirm_long_run=req.confirm_long_run,
            on_before_gpu_start=before_gpu,
        )
        return {"ok": True, "job": job, "model": model_hook.status()}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/training/jobs/{run_id}/logs", dependencies=[Depends(require_admin_auth)])
def training_job_logs(run_id: str, tail: int = Query(default=300, ge=1, le=2000)) -> dict[str, Any]:
    try:
        return {"ok": True, **training_hook.read_logs(run_id, tail=tail)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/training/jobs/{run_id}/stream", dependencies=[Depends(require_admin_auth)])
def training_job_stream(run_id: str):
    try:
        training_hook.get_job(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return StreamingResponse(training_hook.stream_logs(run_id), media_type="text/event-stream")


@app.post("/api/training/jobs/{run_id}/stop", dependencies=[Depends(require_admin_auth)])
def stop_training_job(run_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "job": training_hook.stop_job(run_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/admin/telemetry", dependencies=[Depends(require_admin_auth)])
def admin_telemetry() -> dict[str, Any]:
    return {
        "audience": "sysadmin_only",
        "gpu": gpu_telemetry(),
        "model": model_hook.status(),
        "cpp": cpp_health(),
        "minio": list_artifacts(),
        "modalities": teach_hook.modality_capabilities(),
        "advisories": read_advisories(limit=20),
        "ports": scan_stack_ports(),
    }


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("API_HOST", "127.0.0.1")
    uvicorn.run(app, host=host, port=APP_PORT, log_level="info")
