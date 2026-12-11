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

import base64
import binascii
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import uuid
from pathlib import Path
from typing import Any

_API_DIR = str(Path(__file__).resolve().parent)
_STACK_ROOT = str(Path(__file__).resolve().parents[2])
for _p in (_STACK_ROOT, _API_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from engine.app import apps_status, register_app_routers
from hooks.auth_hook import (
    AccessChangedError,
    AuthAccessHook,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    SETTING_CUSTOMER_CHAT_ENABLED,
)
from hooks.billing_hook import BillingLedgerHook
from hooks.chat_guard import format_symon_prompt
from hooks.connector_hook import ConnectorRegistry
from hooks.cpp_hook import cpp_health, cpp_models
from hooks.cpp_openweight import cpp_chat_completion, cpp_chat_completion_stream
from hooks.dot_hook import DotHook
from hooks.ide_hook import IdeBridgeHook, IdeWorkspaceLockedError
from hooks.minio_hook import list_artifacts, sync_action
from hooks.model_hook import ModelRuntimeHook
from hooks.teach_hook import TeachMemoryHook
from hooks.telemetry_hook import gpu_telemetry, host_compute_telemetry, read_advisories, scan_stack_ports
from hooks.training_hook import TrainingControlHook
from inputs.registry import ApiInputRegistry
from outputs.registry import ApiOutputRegistry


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

_USER_CHAT_LOCKS_GUARD = threading.Lock()
_USER_CHAT_LOCKS: dict[int, threading.Lock] = {}

dot_hook = DotHook()
ide_hook = IdeBridgeHook()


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
connector_hook = ConnectorRegistry()
api_input_registry = ApiInputRegistry()
api_output_registry = ApiOutputRegistry()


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
register_app_routers(app)


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage]
    max_tokens: int = Field(default=512, ge=1, le=4096)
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
    return format_symon_prompt([{"role": m.role, "content": m.content} for m in messages])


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
    merged = _merged_models_with_activations()
    enabled_map = {m["id"]: bool(m.get("enabled", False)) for m in merged}
    local_ckpts = [
        c
        for c in model_hook.discover_local_checkpoints()
        if enabled_map.get(_infer_catalog_model_id(c.get("rel_path") or c.get("id")), True)
    ]
    merged_by_id = {m["id"]: m for m in merged}
    data = []
    for c in local_ckpts:
        inferred_mid = _infer_catalog_model_id(c.get("rel_path") or c.get("id"))
        data.append(
            {
                "id": c["id"],
                "object": "model",
                "path": c["path"],
                "rel_path": c["rel_path"],
                "size_mb": c["size_mb"],
                "active": c["active"],
                "model_id": inferred_mid,
                "enabled": bool(merged_by_id.get(inferred_mid, {}).get("enabled")),
            }
        )
    commissioned = [
        {
            "id": m["id"],
            "name": m.get("name", m["id"]),
            "enabled": bool(m.get("enabled")),
            "status": m.get("status", "planned_recipe"),
            "servable": _has_servable_runtime(m["id"]),
        }
        for m in merged
        if m.get("enabled")
    ]
    return {
        "object": "list",
        "active_model": model_hook.model_id,
        "data": data,
        "commissioned_models": commissioned,
        "enabled_models": [m["id"] for m in commissioned],
        "disabled_models": [m["id"] for m in merged if not m.get("enabled")],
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
        "customer_chat_status": _customer_chat_status_payload(),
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


class CreateCustomerTokenRequest(BaseModel):
    label: str = Field(default="Symon API Key", min_length=1, max_length=64)


def _require_session_or_customer_bearer(
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    """Authenticate either a logged-in session user OR a valid scoped Bearer API key."""
    user = _extract_session_user(request, symon_session)
    if user is not None:
        return user
    if authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if ADMIN_TOKEN and provided == ADMIN_TOKEN:
            return {"id": 0, "email": "admin-token@symoneural.local", "role": "owner", "active": True}
        adm_tok = auth_hook.verify_api_token(provided, required_scope="symontraining")
        if adm_tok is not None:
            adm_user = auth_hook.get_user_by_id(int(adm_tok["user_id"]))
            if adm_user is not None:
                return adm_user
        cust_tok = auth_hook.verify_customer_api_token(provided)
        if cust_tok is not None:
            cust_user = auth_hook.get_user_by_id(int(cust_tok["user_id"]))
            if cust_user is not None:
                return cust_user
        raise HTTPException(status_code=401, detail="Invalid or revoked Bearer token.")
    raise HTTPException(status_code=401, detail="Authentication required.")


@app.get("/api/billing/tokens")
def list_customer_tokens(user: dict[str, Any] = Depends(require_logged_in_user)) -> dict[str, Any]:
    return {"ok": True, "tokens": auth_hook.list_customer_api_tokens(int(user["id"]))}


@app.post("/api/billing/tokens")
def create_customer_token(
    req: CreateCustomerTokenRequest,
    user: dict[str, Any] = Depends(require_logged_in_user),
) -> dict[str, Any]:
    try:
        tok = auth_hook.create_customer_api_token(int(user["id"]), req.label)
        return {"ok": True, "token": tok}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/billing/tokens/{token_id}")
def delete_customer_token(
    token_id: int,
    user: dict[str, Any] = Depends(require_logged_in_user),
) -> dict[str, Any]:
    revoked = auth_hook.revoke_customer_api_token(int(user["id"]), token_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="API key not found or already revoked.")
    return {"ok": True}


class DotUpdateRequest(BaseModel):
    name: str | None = Field(default=None, max_length=60)
    color: str | None = Field(default=None, max_length=24)
    persona: str | None = Field(default=None, max_length=500)
    proactive_enabled: bool | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=1440)


class DotCreateTaskRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    instructions: str = Field(..., min_length=1, max_length=1200)
    target_url: str = Field(default="", max_length=300)
    cadence_minutes: int = Field(default=60, ge=5, le=1440)


class DotTaskPatchRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=24)


class DotApprovalDecisionRequest(BaseModel):
    decision: str = Field(..., min_length=1, max_length=24)


class DotTickRequest(BaseModel):
    task_id: int | None = None
    prompt: str = Field(default="", max_length=1200)


def _dot_infer(messages: list[dict[str, str]], max_tokens: int) -> dict[str, Any]:
    backend = CHAT_DEFAULT_BACKEND if CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
    if backend == "cpp":
        res = cpp_chat_completion(
            {"messages": messages, "max_tokens": max_tokens, "temperature": 0.25, "top_p": 0.9, "_connector_verified": True}
        )
        msg = ((res.get("choices") or [{}])[0].get("message") or {})
        usage = res.get("usage") or {}
        return {
            "content": str(msg.get("content") or ""),
            "prompt_tokens": int(usage.get("prompt_tokens") or 1),
            "completion_tokens": int(usage.get("completion_tokens") or 1),
        }
    prompt_str = format_symon_prompt(messages)
    out = model_hook.generate(prompt_str, max_tokens=max_tokens, temperature=0.25, top_p=0.9)
    return {
        "content": str(out.get("text") or ""),
        "prompt_tokens": int(out.get("prompt_tokens") or 1),
        "completion_tokens": int(out.get("completion_tokens") or 1),
    }


@app.get("/api/dot")
def dot_overview(user: dict[str, Any] = Depends(_require_session_or_customer_bearer)) -> dict[str, Any]:
    snap = dot_hook.get_snapshot(int(user["id"]))
    bal = billing_hook.get_balance(int(user["id"]), user["email"])
    return {
        "ok": True,
        "balance_tokens": bal,
        "customer_chat_enabled": _customer_chat_enabled(),
        **snap,
    }


@app.put("/api/dot")
def dot_update_profile(
    req: DotUpdateRequest,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    dot = dot_hook.update_dot(
        int(user["id"]),
        name=req.name,
        color=req.color,
        persona=req.persona,
        proactive_enabled=req.proactive_enabled,
        interval_minutes=req.interval_minutes,
    )
    return {"ok": True, "dot": dot}


@app.post("/api/dot/tasks")
def dot_add_task(
    req: DotCreateTaskRequest,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    try:
        task = dot_hook.create_task(
            int(user["id"]),
            title=req.title,
            instructions=req.instructions,
            target_url=req.target_url,
            cadence_minutes=req.cadence_minutes,
        )
        return {"ok": True, "task": task}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/dot/tasks/{task_id}")
def dot_patch_task(
    task_id: int,
    req: DotTaskPatchRequest,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    try:
        task = dot_hook.set_task_status(int(user["id"]), task_id, req.status)
        return {"ok": True, "task": task}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/dot/tasks/{task_id}")
def dot_delete_task(
    task_id: int,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    if not dot_hook.delete_task(int(user["id"]), task_id):
        raise HTTPException(status_code=404, detail="Task not found.")
    return {"ok": True}


@app.post("/api/dot/approvals/{approval_id}/decide")
def dot_decide_approval(
    approval_id: int,
    req: DotApprovalDecisionRequest,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    try:
        appr = dot_hook.decide_approval(int(user["id"]), approval_id, req.decision)
        return {"ok": True, "approval": appr}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/dot/tick")
def dot_manual_tick(
    req: DotTickRequest,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    lock = _get_user_chat_lock(int(user["id"]))
    if not lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another Symon Dot or chat request is already running.")
    try:
        res = dot_hook.run_tick(
            user_id=int(user["id"]),
            email=user["email"],
            role=user["role"],
            billing_hook=billing_hook,
            customer_chat_enabled_fn=_customer_chat_enabled,
            infer_fn=_dot_infer,
            task_id=req.task_id,
            manual_prompt=req.prompt,
        )
        return res
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Symon Dot inference error: {exc}") from exc
    finally:
        lock.release()


class CommercialInquiryRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    email: str = Field(..., min_length=3, max_length=160)
    company: str = Field(default="", max_length=120)
    tier: str = Field(default="Private AI Appliance ($500–$2,500)", max_length=120)
    notes: str = Field(default="", max_length=1500)


@app.post("/api/commercial/inquiries")
def create_commercial_inquiry(req: CommercialInquiryRequest) -> dict[str, Any]:
    try:
        inq = billing_hook.create_inquiry(
            name=req.name,
            email=req.email,
            company=req.company,
            tier=req.tier,
            notes=req.notes,
        )
        return {"ok": True, "inquiry": inq}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/commercial/inquiries")
def admin_list_inquiries(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, "inquiries": billing_hook.list_inquiries()}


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

    if len(parts) >= 5 and parts[0] == "symon-322m-instruct" and parts[1] == "sft" and parts[2] == "runs":
        run_group = "/".join(parts[3:5]) if len(parts) >= 6 else parts[3]
        track = f"symon-322m-instruct/sft · {run_group}"
    elif len(parts) >= 3 and parts[0] == "symon-322m-instruct" and parts[1] == "align":
        track = "symon-322m-instruct · align/live-teach"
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


# --- Site-wide Settings (Customer Chat On/Off switch + audit) ---
# Server-authoritative on/off switch for customer-facing chat generation.
# The switch is read before any inference, tool dispatch, or token debit on
# /v1/chat/completions, so flipping OFF stops new generations across every
# equivalent public chat entry point and costs no tokens. Changes are
# persisted via the `settings` table in the AuthAccessHook SQLite database,
# survive restarts, and every change writes a row to `settings_audit`
# recording who changed it and when. RBAC is enforced on the server by
# require_logged_in_admin; the client confirmation modal is UX only.
_CUSTOMER_CHAT_OFF_MESSAGE = (
    "Chat is temporarily unavailable. An administrator has paused new chat generations. "
    "Sign-in, history, administration, and training remain available. "
    "An already streaming response will finish; please try again in a few minutes."
)


def _customer_chat_enabled() -> bool:
    """Return the current customer-chat on/off setting (defaults to ON if unset)."""
    return auth_hook.get_bool_setting(SETTING_CUSTOMER_CHAT_ENABLED, default=True)


def _customer_chat_status_payload() -> dict[str, Any]:
    """Shared live status body for /api/chat/status, /api/auth/status, and /api/admin/settings."""
    enabled = _customer_chat_enabled()
    active_meta = _active_chat_meta()
    backend = active_meta["active_backend"]
    backend_ready = bool(cpp_health().get("up")) if backend == "cpp" else (model_hook.model is not None)

    merged = _merged_models_with_activations()
    merged_by_id = {m["id"]: m for m in merged}
    activations = auth_hook.get_model_activations()
    active_mid = _infer_catalog_model_id(active_meta["active_model_label"])
    active_info = merged_by_id.get(active_mid)
    if active_info is not None:
        active_model_enabled = bool(active_info.get("enabled"))
    elif active_mid in activations:
        active_model_enabled = bool(activations[active_mid].get("enabled"))
    else:
        active_model_enabled = True
    active_model_servable = _has_servable_runtime(active_mid)
    commissioned_servable = [
        m["id"] for m in merged if m.get("enabled") and _has_servable_runtime(m["id"])
    ]
    catalog_empty_models = bool(merged and not commissioned_servable)

    if not enabled:
        unavailable_reason = "customer_chat_disabled"
    elif not active_model_enabled or not active_model_servable or catalog_empty_models:
        unavailable_reason = "model_disabled"
    elif not backend_ready:
        unavailable_reason = "backend_offline"
    else:
        unavailable_reason = None

    return {
        "customer_chat_enabled": enabled,
        "label": "Customer Chat",
        "message": None if enabled else _CUSTOMER_CHAT_OFF_MESSAGE,
        "switch_scope": "Rejects new customer-facing chat generation before inference, tool "
        "dispatch, or token debit; an already accepted stream finishes normally.",
        "active_backend": backend,
        "backend_ready": backend_ready,
        "active_model_id": active_mid,
        "active_model_label": active_meta["active_model_label"],
        "active_model_enabled": active_model_enabled,
        "active_model_servable": active_model_servable,
        "enabled_models": commissioned_servable,
        "enabled_models_count": len(commissioned_servable),
        "customer_chat_available": bool(enabled and backend_ready and active_model_enabled and active_model_servable),
        "admin_chat_available": bool(backend_ready and (len(commissioned_servable) > 0 if merged else active_model_enabled)),
        "unavailable_reason": unavailable_reason,
    }


@app.get("/api/chat/status")
def public_chat_status() -> dict[str, Any]:
    """Public endpoint used by the chat UI to decide whether to disable the composer."""
    return {"ok": True, **_customer_chat_status_payload()}


class AdminCustomerChatSwitchRequest(BaseModel):
    enabled: bool
    note: str = ""


class AdminModelActivationRequest(BaseModel):
    enabled: bool
    note: str = ""


def _infer_catalog_model_id(raw: str | None) -> str:
    txt = str(raw or "").strip().lower()
    if not txt or txt in ("default", "symon", "symon-322m", "symon322m", "cpp") or any(
        tok in txt for tok in ("fineweb_322m", "sft_chat_322m", "tiny_shakespeare", "tinystories", "pretrain/", "sft/", "align/")
    ):
        return "symon-322m-instruct"
    for m in training_hook.discover_models():
        mid = str(m["id"]).lower()
        if txt == mid or mid in txt:
            return m["id"]
    return "symon-322m-instruct"


def _has_servable_runtime(model_id: str) -> bool:
    if model_id == "symon-322m-instruct":
        return True
    stack_root = Path(os.environ.get("SYMON_TRAINING_ROOT", str(Path(__file__).resolve().parents[2] / "training")))
    exp_dir = stack_root / model_id / "exports"
    if exp_dir.is_dir() and any(exp_dir.rglob("*")):
        return True
    ckpt_dir = stack_root / model_id / "checkpoints"
    if ckpt_dir.is_dir() and any(ckpt_dir.rglob("*.pt")):
        return True
    return False


def _enforce_model_activation(requested: str | None, *, require_servable: bool = False) -> str:
    merged = {m["id"]: m for m in _merged_models_with_activations()}
    target_mid = _infer_catalog_model_id(requested)
    info = merged.get(target_mid)
    if info is not None and not bool(info.get("enabled")):
        raise HTTPException(
            status_code=403,
            detail=f"Model '{target_mid}' is disabled in Administration -> Models.",
        )
    if require_servable and info is not None and not _has_servable_runtime(target_mid):
        raise HTTPException(
            status_code=503,
            detail=(
                f"Model '{target_mid}' is enabled in Administration, but has no exported/loaded serving weights yet. "
                f"Complete docs/{target_mid}.md commissioning before routing inference to it."
            ),
        )
    return target_mid


def _merged_models_with_activations() -> list[dict[str, Any]]:
    """Return every Symon model enriched with persisted commissioning enable/disable status."""
    activations = auth_hook.get_model_activations()
    os_active = {p.get("model_id") for p in training_hook.discover_live_os_trainers()}
    out: list[dict[str, Any]] = []
    for m in training_hook.discover_models():
        mid = m["id"]
        act = activations.get(mid)
        enabled = bool(act["enabled"]) if act is not None else (m.get("status") == "active_local")
        out.append(
            {
                **m,
                "enabled": enabled,
                "is_training": mid in os_active,
                "activation": act or {
                    "enabled": enabled,
                    "updated_utc": "",
                    "updated_by_email": "seed:default",
                    "note": "",
                },
            }
        )
    return out


@app.get("/api/admin/models")
def admin_list_models(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    """List every Symon model with commissioning enable/disable status and activation audit history."""
    return {
        "ok": True,
        "models": _merged_models_with_activations(),
        "audit": auth_hook.list_model_activation_audit(limit=30),
    }


@app.put("/api/admin/models/{model_id}")
def admin_set_model_activation(
    model_id: str,
    req: AdminModelActivationRequest,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    """Admin/Owner-only commissioning switch for activating or disabling a Symon model."""
    known = {m["id"] for m in training_hook.discover_models()}
    if model_id not in known:
        raise HTTPException(status_code=404, detail=f"Unknown model_id: {model_id}")
    change = auth_hook.set_model_activation(
        model_id,
        req.enabled,
        actor_user_id=int(admin["id"]),
        actor_email=str(admin.get("email") or ""),
        note=req.note or (f"Commissioned & activated {model_id}" if req.enabled else f"Disabled {model_id}"),
    )
    return {
        "ok": True,
        "change": change,
        "models": _merged_models_with_activations(),
        "audit": auth_hook.list_model_activation_audit(limit=30),
    }


@app.get("/api/admin/settings")
def admin_list_settings(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    """Returns every known site-wide setting plus recent audit history."""
    return {
        "ok": True,
        "settings": auth_hook.list_settings(),
        "audit": auth_hook.list_settings_audit(limit=20),
        "customer_chat_status": _customer_chat_status_payload(),
    }


@app.put("/api/admin/settings/customer_chat_enabled")
def admin_set_customer_chat_enabled(
    req: AdminCustomerChatSwitchRequest,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    """Admin-only toggle for the Customer Chat server-side switch.

    Server-enforced: non-admin callers are rejected by the dependency above
    with 403 before reaching this handler. The client UI additionally shows
    a confirmation modal, but that is UX only and never load-bearing.
    """
    note = (req.note or "").strip()[:280]
    result = auth_hook.set_setting(
        SETTING_CUSTOMER_CHAT_ENABLED,
        req.enabled,
        actor_user_id=int(admin["id"]),
        actor_email=str(admin.get("email") or ""),
        note=note or ("admin toggled customer chat ON" if req.enabled else "admin toggled customer chat OFF"),
    )
    return {
        "ok": True,
        "change": result,
        "customer_chat_status": _customer_chat_status_payload(),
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
    _enforce_model_activation(req.checkpoint, require_servable=False)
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


@app.get("/api/admin/readiness")
def admin_commercial_readiness(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    """Read-only Commercial Readiness report: evaluated existing candidates, one bounded next
    action, explicit release gates with provenance/commercial-use flags, and planned tracks."""
    stack_root = Path(__file__).resolve().parents[2]
    eval_path = stack_root / "training/docs/receipts/2026-12-09-commercial-readiness-eval.json"
    eval_data: dict[str, Any] = {}
    if eval_path.is_file():
        try:
            eval_data = json.loads(eval_path.read_text(encoding="utf-8"))
        except Exception:
            eval_data = {}

    gates = [
        {
            "id": "template_stop_guard",
            "title": "Prompt Template, Stop Config & Control-Tag Guard",
            "status": "pass",
            "blocking": False,
            "summary": "C++ llama-server routed via /v1/completions with native User:/Assistant: prompt, explicit turn/role-echo/invented-speaker stop guards, and chunk-boundary StreamingStopGuard (0 raw control tags across all candidate probes and split-chunk tests).",
        },
        {
            "id": "connector_grounding",
            "title": "Server-Side Connector Grounding & Anti-Hallucination",
            "status": "pass",
            "blocking": False,
            "summary": "Connector visibility and allowlisted read-only tools execute upstream via session-scoped server state (GET /api/chat/connectors + ConnectorRegistry). Kalshi MCP is honestly reported as not_configured until wired; browser-saved Plugins picker entries never fake connection; model prose cannot invent Google searches, speaker transcripts, or tool executions.",
        },
        {
            "id": "held_out_chat_quality",
            "title": "Held-Out Quality, Unseen Greetings & Follow-Ups",
            "status": "blocked",
            "blocking": True,
            "summary": "HOLD FOR COMMERCIAL CHAT RELEASE: None of the 3 candidates (17k served GGUF, 36k FineWeb base, or 100-step SFT Baseline A in its exact <|endoftext|> turn format) passes unseen greetings, two-turn follow-ups, factual/instruction/coding tasks, or raw-model tool abstention.",
        },
        {
            "id": "provenance_commercial_clearance",
            "title": "Dataset, Tokenizer & Model Commercial-Use Clearance",
            "status": "review_required",
            "blocking": True,
            "summary": "Chat-SFT training inputs switched to Apache-2.0 sources: OpenAssistant/oasst2@179dd21fc5 (ready English conversation trees) + CohereLabs/aya_dataset@f9ea0458 (default/train eng, original-annotations only). Pretrain: FineWeb-Edu (ODC-By 1.0, attribution required). Tokenizer: GPT-2 tiktoken (MIT). Serving: llama.cpp (MIT), MinIO (AGPL-3.0 external HTTP S3 only). Per-source revision and per-file SHA-256 are recorded in training/.../commercial-7h/frozen/MANIFEST.json and re-verified by the 7h preflight before Run. REVIEW REQUIRED before commercial public serving: legal confirmation that Apache-2.0 on the dataset repos covers the full distribution and derivative-model terms the intended commercial use needs; UltraChat 200k artifacts remain on disk but are NOT used by this training run.",
        },
        {
            "id": "reproducible_checkpoints",
            "title": "Reproducible Checkpoints & Verified Storage",
            "status": "pass",
            "blocking": False,
            "summary": "Paired Baseline A/B proved 267/267 model tensors + 798/798 optimizer tensors bit-exact; 24/24 artifacts (31.33 GiB) SHA-256 verified in MinIO; repro_sft.py fixed to write new runs to gitignored in-project runs/ instead of RAM-backed /tmp.",
        },
        {
            "id": "serving_export_rollback",
            "title": "Candidate Export, Serving Latency/VRAM & Rollback",
            "status": "pending",
            "blocking": True,
            "summary": "Pending candidate passing held-out quality gate: export Q8_0 GGUF from approved SFT checkpoint, benchmark CUDA/CPU latency and VRAM, verify clean 'Hello' stop on live llama-server, and preserve rollback to prior GGUF.",
        },
    ]

    recommended_next_action = {
        "title": "Run One Bounded Offline Chat SFT Candidate from Pinned 36k Base",
        "ready_to_launch_automatically": False,
        "why": (
            "Held-out evaluation proved the 17k served base and 36k base do not stop cleanly on 'Hello' "
            "or follow instructions, while 100-step SFT Baseline A learned clean turn stopping and multi-turn "
            "recall but was too short (100 steps / 1,889 rows) for factual and coding accuracy."
        ),
        "spec": {
            "base_checkpoint": "training/symon-322m-instruct/pretrain/checkpoints/best.pt",
            "base_sha256": "aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a",
            "dataset_manifest": "training/symon-322m-instruct/sft/data/commercial-7h/frozen/MANIFEST.json",
            "dataset_sources": "OpenAssistant/oasst2@179dd21fc5 (Apache-2.0) + CohereLabs/aya_dataset@f9ea0458 eng/original (Apache-2.0)",
            "proposed_rows": 25661,
            "proposed_steps": 2280,
            "batching": "micro=4 x accum=8 (32 dialogues/step), grad_ckpt=True, SEED=42",
            "lr_schedule": "5e-5 -> 5e-6 cosine with 100 warmup steps",
            "output_dir": "training/symon-322m-instruct/sft/runs/commercial-7h/sft-chat-7h-<ts> (gitignored, persistent ext4)",
        },
        "acceptance_criteria": [
            "Clean stop (finish_reason=stop, 0 control tags) on 'Hello' and multi-turn recall.",
            "Accurate factual answers ('Why is the sky blue?', 'Capital of France'), exact 3-line instruction formatting, and valid Python reverse_string function.",
            "Commercial-use provenance review completed before any public serving promotion.",
            "Zero serving swap until post-export GGUF passes live latency, VRAM, and stop verification.",
        ],
        "prereq_note": "No GPU training, model promotion, or GGUF swap runs automatically from this screen. Launch only after explicit approval and in AMD headless GPU compute mode.",
    }

    planned_tracks = [
        {"id": "long_context_322m", "name": "Long Context 322M (4k-8k RoPE)", "status": "planned", "runnable": False},
        {"id": "moe_sparse_600m", "name": "Sparse MoE 600M", "status": "planned", "runnable": False},
        {"id": "code_lora_322m", "name": "Code LoRA 322M", "status": "planned", "runnable": False},
        {"id": "reasoning_grpo_322m", "name": "Reasoning GRPO 322M", "status": "planned", "runnable": False},
        {"id": "custom_docs_lora", "name": "Custom Docs LoRA", "status": "planned", "runnable": False},
        {"id": "synthetic_textbooks", "name": "Synthetic Textbooks", "status": "planned", "runnable": False},
        {"id": "dpo_align_322m", "name": "DPO Alignment 322M", "status": "planned", "runnable": False},
    ]

    return {
        "ok": True,
        "release_status": "hold",
        "blocking_gate": "held_out_chat_quality",
        "active_chat": _active_chat_meta(),
        "evaluation": eval_data,
        "gates": gates,
        "recommended_next_action": recommended_next_action,
        "planned_tracks": planned_tracks,
    }


@app.get("/api/chat/connectors")
def chat_connectors_status(
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
):
    """Return truthful server-side, session-scoped connector status (read-only).

    Signed-out requests return 401 with explicit `state: "needs_sign_in"`.
    Browser-saved Plugins picker entries and connectors active in other assistants
    are NEVER treated as connected to Symon.
    """
    user = _extract_session_user(request, symon_session)
    bearer_admin = False
    if user is None and authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if (ADMIN_TOKEN and provided == ADMIN_TOKEN) or (
            auth_hook.verify_api_token(provided, required_scope="symontraining") is not None
        ):
            bearer_admin = True
        else:
            return JSONResponse(
                status_code=401,
                content={
                    "ok": False,
                    "authenticated": False,
                    "state": "needs_sign_in",
                    "detail": "Invalid or revoked Bearer token. Sign in to check session connector status.",
                },
            )
    if user is None and not bearer_admin:
        return JSONResponse(
            status_code=401,
            content={
                "ok": False,
                "authenticated": False,
                "state": "needs_sign_in",
                "detail": "Sign in at /symonchat/ to check session connector status.",
            },
        )
    return {
        "ok": True,
        "authenticated": True,
        "session_scoped": True,
        "connectors": connector_hook.list_session_connectors(user=user, authenticated=True),
        "note": (
            "Server-verified session connector state. Browser-saved Plugins picker entries "
            "or connectors working in another assistant are not connected to SymonChat."
        ),
    }


@app.post("/v1/chat/completions")
def chat_completions(
    req: ChatCompletionRequest,
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
):
    # Commercial token metering & strict auth:
    # Anonymous generation is completely disabled across all chat paths.
    # Accepts either a valid logged-in session cookie OR a valid owner/admin Bearer token.
    user = _extract_session_user(request, symon_session)
    bearer_admin = False
    if user is None and authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if (ADMIN_TOKEN and provided == ADMIN_TOKEN) or (
            auth_hook.verify_api_token(provided, required_scope="symontraining") is not None
        ):
            bearer_admin = True
        else:
            cust_tok = auth_hook.verify_customer_api_token(provided)
            if cust_tok is not None:
                user = auth_hook.get_user_by_id(int(cust_tok["user_id"]))
            if user is None:
                raise HTTPException(status_code=401, detail="Invalid or revoked Bearer token.")

    if user is None and not bearer_admin:
        raise HTTPException(status_code=401, detail="Please sign in at /symonchat/ to chat with Symon.")

    # --- Customer Chat Switch (server-authoritative, before any work) ---
    # When the Administration-controlled Customer Chat switch is OFF, reject
    # every new customer-facing chat generation server-side BEFORE touching
    # the inference model, the connector dispatcher, or the token wallet.
    # Owners/admins and valid admin Bearer tokens are allowed through so the
    # team can still probe quality while customers are paused; an already
    # accepted stream running on another request is unaffected by this check.
    is_admin_caller = bearer_admin or (user is not None and user["role"] in ("owner", "admin"))
    if not is_admin_caller and not _customer_chat_enabled():
        raise HTTPException(status_code=503, detail=_CUSTOMER_CHAT_OFF_MESSAGE)

    meter_user: dict[str, Any] | None = None
    user_lock: threading.Lock | None = None
    if user is not None and user["role"] not in ("owner", "admin"):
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

    try:
        _enforce_model_activation(req.model, require_servable=True)
    except HTTPException:
        _release_lock()
        raise

    # Upstream server-side connector state & allowlisted read-only tool routing:
    # Connector visibility, status, and tool execution ALWAYS come from server session
    # state — NEVER from free-text model guessing or browser-local plugin bookmarks.
    upstream_connector = connector_hook.maybe_handle_chat_connector_request(
        [m.model_dump() for m in req.messages],
        user=user,
        authenticated=True,
    )
    if upstream_connector is not None:
        try:
            rem_bal = (
                int(billing_hook.get_balance(meter_user["id"], meter_user["email"]))
                if meter_user is not None
                else None
            )
        finally:
            _release_lock()

        reply_text = str(upstream_connector["reply"])
        tool_execs = list(upstream_connector.get("tool_executions") or [])
        usage_out: dict[str, Any] = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
        if rem_bal is not None:
            usage_out["remaining_tokens"] = rem_bal
        conn_model_id = f"{active_meta['active_model_label']} · connector-check"
        req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())

        if req.stream:
            def _connector_stream():
                content_chunk = {
                    "id": req_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": conn_model_id,
                    "choices": [{"index": 0, "delta": {"content": reply_text}, "finish_reason": None}],
                }
                yield f"data: {json.dumps(content_chunk)}\n\n"
                meta_chunk = {
                    "id": req_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": conn_model_id,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": usage_out,
                    "tool_executions": tool_execs,
                }
                yield f"data: {json.dumps(meta_chunk)}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(_connector_stream(), media_type="text/event-stream")

        return {
            "id": req_id,
            "object": "chat.completion",
            "created": created,
            "model": conn_model_id,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": reply_text},
                    "finish_reason": "stop",
                }
            ],
            "usage": usage_out,
            "tool_executions": tool_execs,
        }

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


# --- SymonTraining Remote Monitoring & Control Endpoints ---
@app.get("/api/training/overview", dependencies=[Depends(require_admin_auth)])
def training_overview() -> dict[str, Any]:
    ov = training_hook.overview()
    ov["models"] = _merged_models_with_activations()
    active_mid = next((m["id"] for m in ov["models"] if m.get("is_training")), None)
    return {
        "ok": True,
        "auth_required": bool(ADMIN_TOKEN),
        "model": model_hook.status(),
        "gpu": gpu_telemetry(),
        "host": host_compute_telemetry(),
        "cpp": cpp_health(),
        "active_training_model_id": active_mid,
        "live_metrics": training_hook.active_or_latest_metrics(),
        **ov,
    }


@app.get("/api/training/models", dependencies=[Depends(require_admin_auth)])
def training_models() -> dict[str, Any]:
    """Return the model-first Symon catalog merged with persisted commissioning flags."""
    models = _merged_models_with_activations()
    counts: dict[str, int] = {}
    for m in models:
        lu = str(m.get("lineup") or "llm")
        counts[lu] = counts.get(lu, 0) + 1
    return {
        "ok": True,
        "models": models,
        "lineup_counts": counts,
        "engines": training_hook.discover_engines(),
    }


@app.get("/api/training/models/{model_id}/monitor", dependencies=[Depends(require_admin_auth)])
def training_model_monitor(model_id: str, tail: int = Query(default=200, ge=20, le=2000)) -> dict[str, Any]:
    """Per-model live monitoring telemetry, OS process detection, logs, GPU feedback & hardware specs."""
    try:
        mon = training_hook.model_monitor(model_id, tail=tail)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    activations = auth_hook.get_model_activations()
    act = activations.get(model_id)
    mon["model"]["enabled"] = bool(act["enabled"]) if act is not None else (mon["model"].get("status") == "active_local")
    mon["model"]["activation"] = act
    return {
        "ok": True,
        "gpu": gpu_telemetry(),
        "host": host_compute_telemetry(),
        "cpp": cpp_health(),
        "pytorch_runtime": model_hook.status(),
        "gpu_compute_mode": training_hook.gpu_compute_mode_status(),
        **mon,
    }


@app.get("/api/mcp/architecture", dependencies=[Depends(require_admin_auth)])
def mcp_architecture(
    request: Request,
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    """Return clearly separated MCP Inputs (Symon as Client) vs MCP Outputs (Symon as Server)."""
    import urllib.request as _urlreq

    stack_root = Path(__file__).resolve().parents[2]
    user = _extract_session_user(request, symon_session)

    # 1. MCP Inputs (Symon as Client -> external upstream MCP servers/connectors)
    connectors_list = connector_hook.list_session_connectors(user=user, authenticated=True)
    clients_meta_path = stack_root / "bridges/mcp-inputs/clients.json"
    clients_meta = {}
    if clients_meta_path.is_file():
        try:
            clients_meta = json.loads(clients_meta_path.read_text(encoding="utf-8"))
        except Exception:
            clients_meta = {}

    # 2. MCP Outputs (Symon as Server -> tools exported over HTTP/SSE/stdio on :9300)
    outputs_meta_path = stack_root / "bridges/mcp-outputs/servers.json"
    outputs_meta = {}
    if outputs_meta_path.is_file():
        try:
            outputs_meta = json.loads(outputs_meta_path.read_text(encoding="utf-8"))
        except Exception:
            outputs_meta = {}

    mcp_port_file = stack_root / "bridges/mcp-outputs/symon-mcp/PORT"
    mcp_port = mcp_port_file.read_text(encoding="utf-8").strip() if mcp_port_file.is_file() else "9300"
    mcp_base = os.environ.get("MCP_BASE_URL", f"http://127.0.0.1:{mcp_port}").rstrip("/")
    bridge_health: dict[str, Any] = {"status": "offline", "url": mcp_base}
    output_tools: list[dict[str, Any]] = []
    try:
        with _urlreq.urlopen(f"{mcp_base}/health", timeout=0.8) as resp:
            bridge_health = json.loads(resp.read().decode("utf-8"))
        with _urlreq.urlopen(f"{mcp_base}/mcp/tools", timeout=0.8) as resp:
            output_tools = (json.loads(resp.read().decode("utf-8")).get("tools") or [])
    except Exception as exc:
        bridge_health["detail"] = str(exc)

    return {
        "ok": True,
        "inputs": {
            "role": "Symon as MCP Client (consumes external tools)",
            "directory": "bridges/mcp-inputs/",
            "connectors": connectors_list,
            "catalog": clients_meta.get("clients") or [],
        },
        "outputs": {
            "role": "Symon as MCP Server (exposes Symon tools to clients/IDEs)",
            "directory": "bridges/mcp-outputs/symon-mcp/",
            "port": int(mcp_port) if mcp_port.isdigit() else 9300,
            "health": bridge_health,
            "tools": output_tools,
            "servers": outputs_meta.get("servers") or [],
        },
    }


@app.get("/api/apis/architecture", dependencies=[Depends(require_admin_auth)])
def apis_architecture() -> dict[str, Any]:
    """Return clearly separated API Inputs (upstream REST APIs) vs API Outputs (served by Symon)."""
    return {
        "ok": True,
        "inputs": {
            "role": "Symon as HTTP API Client (consumes external REST APIs; secrets from env only)",
            "directory": "engine/api/inputs/",
            "clients": api_input_registry.list_inputs(),
        },
        "outputs": api_output_registry.summary(),
    }


class ApiInputPromptRequest(BaseModel):
    messages: list[ChatMessage]
    model: str | None = None
    max_tokens: int = Field(default=256, ge=1, le=2048)


_HF_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


@app.post("/api/inputs/{client_id}/probe", dependencies=[Depends(require_admin_auth)])
def probe_api_input(client_id: str) -> dict[str, Any]:
    """Run a live connectivity/readiness probe against an external API Input adapter."""
    try:
        return api_input_registry.probe(client_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/inputs/weather/forecast", dependencies=[Depends(require_admin_auth)])
def api_input_weather_forecast(
    latitude: float = Query(default=40.7128, ge=-90.0, le=90.0),
    longitude: float = Query(default=-74.0060, ge=-180.0, le=180.0),
) -> dict[str, Any]:
    """Live Open-Meteo Weather API Input route."""
    try:
        client = api_input_registry.get("weather_api")
        data = client.get_forecast(latitude=latitude, longitude=longitude)  # type: ignore[attr-defined]
        return {"ok": True, "client_id": "weather_api", "forecast": data}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Weather API error: {exc}") from exc


@app.get("/api/inputs/kalshi/markets", dependencies=[Depends(require_admin_auth)])
def api_input_kalshi_markets(
    limit: int = Query(default=10, ge=1, le=50),
    status: str = Query(default="open"),
) -> dict[str, Any]:
    """Live read-only Kalshi market feed route (never orders or trades)."""
    try:
        client = api_input_registry.get("kalshi_api")
        ex_status = client.get_exchange_status()  # type: ignore[attr-defined]
        markets = client.list_markets(limit=limit, status=status)  # type: ignore[attr-defined]
        return {"ok": True, "client_id": "kalshi_api", "read_only": True, "exchange": ex_status, "markets": markets}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Kalshi API error: {exc}") from exc


@app.get("/api/inputs/huggingface/model/{repo_id:path}", dependencies=[Depends(require_admin_auth)])
def api_input_hf_model(repo_id: str) -> dict[str, Any]:
    """Live read-only HuggingFace Hub model card lookup for commissioning."""
    clean = repo_id.strip("/")
    if not _HF_REPO_RE.match(clean):
        raise HTTPException(status_code=400, detail="repo_id must be '<owner>/<model>'")
    try:
        client = api_input_registry.get("huggingface_api")
        info = client.get_model_info(clean)  # type: ignore[attr-defined]
        return {"ok": True, "client_id": "huggingface_api", "model": info}
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=exc.code if exc.code in (400, 404) else 502, detail=f"HuggingFace HTTP {exc.code}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"HuggingFace API error: {exc}") from exc


@app.post("/api/inputs/anthropic/messages", dependencies=[Depends(require_admin_auth)])
def api_input_anthropic_messages(req: ApiInputPromptRequest) -> dict[str, Any]:
    """Admin-only gateway to external Anthropic Messages API (requires ANTHROPIC_API_KEY env)."""
    client = api_input_registry.get("anthropic_api")
    if not client.key_present():
        raise HTTPException(status_code=503, detail="ANTHROPIC_API_KEY is not configured in service environment.")
    try:
        msgs = [{"role": m.role, "content": m.content} for m in req.messages]
        res = client.create_message(msgs, model=req.model or "claude-3-7-sonnet-latest", max_tokens=req.max_tokens)  # type: ignore[attr-defined]
        return {"ok": True, "client_id": "anthropic_api", "response": res}
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Anthropic HTTP {exc.code}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Anthropic API error: {exc}") from exc


@app.post("/api/inputs/openai/chat", dependencies=[Depends(require_admin_auth)])
def api_input_openai_chat(req: ApiInputPromptRequest) -> dict[str, Any]:
    """Admin-only gateway to external OpenAI Chat Completions API (requires OPENAI_API_KEY env)."""
    client = api_input_registry.get("openai_api")
    if not client.key_present():
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured in service environment.")
    try:
        msgs = [{"role": m.role, "content": m.content} for m in req.messages]
        res = client.chat_completion(msgs, model=req.model or "gpt-4.1-mini", max_tokens=req.max_tokens)  # type: ignore[attr-defined]
        return {"ok": True, "client_id": "openai_api", "response": res}
    except urllib.error.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"OpenAI HTTP {exc.code}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"OpenAI API error: {exc}") from exc


@app.get("/api/training/simplified", dependencies=[Depends(require_admin_auth)])
def training_simplified() -> dict[str, Any]:
    """Short-list view of the training dashboard — the only view the main
    screens should show. The Training section used to list every internal lab job
    (TinyShakespeare, TinyStories, smoke SFT, sandbox pipelines…), which crowded the screens that managers actually look at.

    This endpoint returns exactly three items, with actual state:

        1. FineWeb 36k Base — completed, with checkpoint + receipt paths
        2. Train Symon Chat — the one recommended next run, 7-hour wall-clock budget
           from the 36k base (see preflight for exposure measurement); state reflects real on-disk runs
           (not_started / running / complete / blocked). Never promotes
           the 2,000-row smoke run to 'complete'.
        3. Larger Symon Base — a future step, never a runnable job

    Tiny Shakespeare, TinyStories, long-context, and sparse MoE stay in the
    runbook (and in the raw /api/training/jobs catalog), not here. The
    backing scripts, checkpoints and receipts remain on disk unchanged.
    """
    return training_hook.simplified_overview()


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


@app.get("/api/training/preflight/sft_chat_7h", dependencies=[Depends(require_admin_auth)])
def training_preflight_sft_chat_7h() -> dict[str, Any]:
    """Admin-visible readiness check for the Train Symon Chat 7-hour run.

    Returns the full preflight verdict (``ready``, ``checks``, ``reasons``,
    ``blockers``, ``details``, ``planned``). The Admin/Portal Training page
    paints Blocked/Ready from this response. The server also re-runs the
    same preflight inside ``POST /api/training/jobs`` for job_id
    ``sft_chat_7h_from_36k`` so a stale UI cannot push the run through.
    """
    return {"ok": True, **training_hook.preflight_sft_chat_7h()}


@app.get("/api/training/preflight/pipeline_2day", dependencies=[Depends(require_admin_auth)])
def training_preflight_pipeline_2day() -> dict[str, Any]:
    """Admin-visible readiness check for the 2-Day Full Pipeline Run button.

    Returns the full preflight verdict for job_id ``pipeline_2day_pro``.
    The same preflight re-runs inside ``POST /api/training/jobs`` for that
    job id. The single-GPU lock in ``TrainingControlHook.start_job`` also
    prevents this job from starting while ``sft_chat_7h_from_36k`` is
    running (and vice versa) — both jobs are ``uses_gpu=True``, so the
    cross-job rejection is automatic.
    """
    return {"ok": True, **training_hook.preflight_pipeline_2day()}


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
    except training_hook.PreflightBlocked as exc:
        # 409 Conflict with the structured verdict so the Admin UI can repaint
        # the Blocked banner from the authoritative reason list instead of the
        # client's stale copy.
        raise HTTPException(
            status_code=409,
            detail={
                "error": "preflight_blocked",
                "message": str(exc),
                "preflight": exc.verdict,
            },
        ) from exc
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
        "apps": apps_status(),
    }


class IdeDispatchRequest(BaseModel):
    prompt: str = Field(default="", max_length=4000)
    conversation_id: str = Field(default="", max_length=128)
    mode: str = Field(default="accept-edits", max_length=24)
    attachment_ids: list[str] = Field(default_factory=list, max_length=6)


class IdeAttachmentUploadRequest(BaseModel):
    """Owner-only base64 payload for SymonControl IDE attachment uploads."""

    filename: str = Field(..., min_length=1, max_length=160)
    mime_type: str = Field(default="application/octet-stream", max_length=128)
    data_base64: str = Field(..., min_length=1, max_length=29_000_000)


def _decode_attachment_base64(raw_b64: str) -> bytes:
    text = (raw_b64 or "").strip()
    if text.startswith("data:") and "," in text:
        text = text.split(",", 1)[1].strip()
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 attachment payload.") from exc


@app.get("/api/admin/ops/overview", dependencies=[Depends(require_admin_auth)])
def admin_ops_overview() -> dict[str, Any]:
    """Unified owner/admin operational snapshot for the SymonOps iPhone app and Admin console."""
    drives: list[dict[str, Any]] = []
    for label, mount_path in (("/MinIO", "/MinIO"), ("/SymonCloud", "/SymonCloud"), ("/", "/"), ("/home", "/home")):
        p = Path(mount_path)
        if p.exists():
            try:
                du = shutil.disk_usage(p)
                drives.append(
                    {
                        "label": label,
                        "total_gb": round(du.total / (1024**3), 1),
                        "used_gb": round(du.used / (1024**3), 1),
                        "free_gb": round(du.free / (1024**3), 1),
                        "pct_used": round((du.used / du.total) * 100.0, 1) if du.total else 0.0,
                    }
                )
            except OSError:
                pass

    watchdog_path = Path(_STACK_ROOT) / "training" / "watchdog_status.json"
    watchdog_data: dict[str, Any] = {}
    if watchdog_path.is_file():
        try:
            watchdog_data = json.loads(watchdog_path.read_text(encoding="utf-8"))
        except Exception:
            watchdog_data = {}

    rclone_tail = ""
    rc_log = Path("/SymonCloud/cache/rclone/move-bisync.log")
    if rc_log.is_file():
        try:
            lines = rc_log.read_text(encoding="utf-8", errors="replace").splitlines()[-5:]
            rclone_tail = "\n".join(lines)
        except Exception:
            pass

    return {
        "ok": True,
        "customer_chat_enabled": _customer_chat_enabled(),
        "gpu": gpu_telemetry(),
        "host": host_compute_telemetry(),
        "cpp": cpp_health(),
        "active_chat_model": _active_chat_meta(),
        "training": training_hook.active_or_latest_metrics(),
        "watchdog": watchdog_data,
        "drives": drives,
        "rclone_tail": rclone_tail,
        "billing": billing_hook.admin_summary(),
        "ports": scan_stack_ports(),
        "ide": {
            "remote_control": ide_hook.remote_control_status(),
            "workspace_lock": ide_hook.workspace_lock_status(),
            "conversations": ide_hook.list_brain_conversations(limit=10),
            "jobs": ide_hook.list_jobs(limit=10),
            "attachments": ide_hook.list_attachments(limit=15),
        },
    }


@app.get("/api/admin/ide/status", dependencies=[Depends(require_admin_auth)])
def admin_ide_status() -> dict[str, Any]:
    return {
        "ok": True,
        "remote_control": ide_hook.remote_control_status(),
        "workspace_lock": ide_hook.workspace_lock_status(),
        "conversations": ide_hook.list_brain_conversations(limit=15),
        "jobs": ide_hook.list_jobs(limit=20),
        "attachments": ide_hook.list_attachments(limit=20),
    }


@app.get("/api/admin/ide/attachments", dependencies=[Depends(require_admin_auth)])
def admin_ide_attachments(limit: int = Query(default=20, ge=1, le=50)) -> dict[str, Any]:
    return {"ok": True, "attachments": ide_hook.list_attachments(limit=limit)}


@app.post("/api/admin/ide/attachments", dependencies=[Depends(require_admin_auth)])
def admin_ide_upload_attachment(
    req: IdeAttachmentUploadRequest,
    request: Request,
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    """Store an uploaded screenshot, photo, document, or log inside the owner IDE workspace."""
    user = _extract_session_user(request, symon_session)
    who = user["email"] if user else "owner-token"
    raw_bytes = _decode_attachment_base64(req.data_base64)
    try:
        att = ide_hook.save_attachment(
            filename=req.filename,
            raw_bytes=raw_bytes,
            mime_type=req.mime_type,
            uploaded_by=who,
        )
        return {"ok": True, "attachment": att}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/ide/attachments/{att_id}/download", dependencies=[Depends(require_admin_auth)])
def admin_ide_download_attachment(att_id: str) -> FileResponse:
    """Download a stored owner IDE attachment by ID."""
    att = ide_hook.get_attachment(att_id)
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    return FileResponse(att["abs_path"], filename=att["filename"], media_type=att["mime_type"])


@app.delete("/api/admin/ide/attachments/{att_id}", dependencies=[Depends(require_admin_auth)])
def admin_ide_delete_attachment(att_id: str) -> dict[str, Any]:
    """Delete an uploaded owner IDE attachment by ID."""
    if not ide_hook.delete_attachment(att_id):
        raise HTTPException(status_code=404, detail="Attachment not found.")
    return {"ok": True, "deleted": att_id}


@app.get("/api/admin/ide/conversations/{conversation_id}/messages", dependencies=[Depends(require_admin_auth)])
def admin_ide_messages(conversation_id: str, limit: int = Query(default=30, ge=1, le=80)) -> dict[str, Any]:
    try:
        msgs = ide_hook.read_transcript(conversation_id, limit=limit)
        return {"ok": True, "conversation_id": conversation_id, "messages": msgs}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/ide/dispatch", dependencies=[Depends(require_admin_auth)])
def admin_ide_dispatch(
    req: IdeDispatchRequest,
    request: Request,
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    user = _extract_session_user(request, symon_session)
    who = user["email"] if user else "owner-token"
    try:
        job = ide_hook.dispatch_prompt(
            prompt=req.prompt,
            conversation_id=req.conversation_id,
            mode=req.mode,
            requested_by=who,
            attachment_ids=req.attachment_ids,
        )
        return {"ok": True, "job": job}
    except IdeWorkspaceLockedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/ide/jobs/{job_id}", dependencies=[Depends(require_admin_auth)])
def admin_ide_job(job_id: str) -> dict[str, Any]:
    job = ide_hook.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="IDE job not found.")
    return {"ok": True, "job": job}


def _start_dot_scheduler_if_enabled() -> None:
    if os.environ.get("SYMON_DOT_SCHEDULER", "0") != "1":
        return

    def _loop() -> None:
        while True:
            time.sleep(60)
            try:
                for uid in dot_hook.due_user_ids(limit=5):
                    u = auth_hook.get_user_by_id(uid)
                    if not u or not u.get("active"):
                        continue
                    lock = _get_user_chat_lock(uid)
                    if not lock.acquire(blocking=False):
                        continue
                    try:
                        dot_hook.run_tick(
                            user_id=uid,
                            email=u["email"],
                            role=u["role"],
                            billing_hook=billing_hook,
                            customer_chat_enabled_fn=_customer_chat_enabled,
                            infer_fn=_dot_infer,
                        )
                    finally:
                        lock.release()
            except Exception:
                pass

    t = threading.Thread(target=_loop, name="symon-dot-scheduler", daemon=True)
    t.start()


_start_dot_scheduler_if_enabled()


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("API_HOST", "127.0.0.1")
    uvicorn.run(app, host=host, port=APP_PORT, log_level="info")
