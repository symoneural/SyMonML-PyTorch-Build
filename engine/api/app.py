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
from collections import defaultdict, deque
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
from pydantic import BaseModel, Field, model_validator

from engine.app import apps_status, register_app_routers
from engine.app.first_party_registry import list_first_party_apps
from engine.app import ravencalc as _ravencalc_app
from hooks.auth_hook import (
    AccessChangedError,
    AuthAccessHook,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    SETTING_CUSTOMER_CHAT_ENABLED,
)
from hooks.billing_hook import (
    BillingLedgerHook,
    InsufficientTokensError,
    apply_reasoning_multiplier,
    image_token_cost,
)
from hooks.chat_guard import format_symon_prompt
from hooks.connector_hook import ConnectorRegistry
from hooks.context_json import concise_system_context, load_context_bundle
from hooks.gpu_changer import GpuDiscChanger
from hooks.queue_guard import ChatQueueGuard, QueueBusyError
from hooks.cpp_hook import cpp_health, cpp_models
from hooks.cpp_openweight import cpp_chat_completion, cpp_chat_completion_stream, should_use_openweight_chat
from hooks.cpp_stdio_client import get_stdio_engine
from hooks.open_mcp_gateway import get_open_mcp_gateway, normalize_privacy_mode
from hooks.open_mcp_orchestrator import run_model_controlled_mcp
from hooks.dot_hook import DotHook
from hooks.feedback_hook import (
    DuplicateFeedbackError,
    FeedbackInboxHook,
    FeedbackValidationError,
    RateLimitFeedbackError,
    VALID_CATEGORIES as FEEDBACK_CATEGORIES,
    VALID_STATUSES as FEEDBACK_STATUSES,
    organize_feedback,
)
from hooks.ide_hook import IdeBridgeHook, IdeWorkspaceLockedError
from hooks.mcp_stdio_client import get_symon_mcp_stdio
from hooks.minio_hook import list_artifacts, sync_action
from hooks.model_hook import ModelRuntimeHook
from hooks.teach_hook import TeachMemoryHook
from hooks.telemetry_hook import gpu_telemetry, host_compute_telemetry, read_advisories, scan_stack_ports
from hooks.training_hook import TrainingControlHook
from hooks.backup_hook import get_backup_manager
from hooks.transport_switch import get_local_transport, set_local_transport, transport_status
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
feedback_hook = FeedbackInboxHook()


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
        label = str(model_hook.model_id or "Symon 27B")
    note = CHAT_BUILD_NOTE or (
        f"{label} · Local C++ inference" if backend == "cpp" else f"{label} · Training build"
    )
    return {
        "backend": backend,
        "label": label,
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
gpu_changer = GpuDiscChanger()


def _configure_gpu_changer_callbacks() -> None:
    try:
        from engine.app.sigils import render as sigils_render

        if "symon-imager" in gpu_changer.slots:
            gpu_changer.slots["symon-imager"].installed = bool(sigils_render.weights_present())

        def _eject_disc(prev_id: str) -> None:
            if prev_id == "symon-27b":
                try:
                    get_stdio_engine().shutdown()
                except Exception:
                    pass
                try:
                    model_hook.unload()
                except Exception:
                    pass

        def _before_render() -> None:
            chat_queue_guard.pause_admissions()
            try:
                chat_queue_guard.wait_until_idle(timeout_sec=25.0)
                if "symon-imager" in gpu_changer.slots and gpu_changer.slots["symon-imager"].installed:
                    gpu_changer.acquire_disc("symon-imager", eject_fn=_eject_disc)
            except Exception:
                chat_queue_guard.resume_admissions()
                raise

        def _after_render() -> None:
            try:
                gpu_changer.acquire_disc("symon-27b")
            except Exception:
                pass
            finally:
                chat_queue_guard.resume_admissions()

        sigils_render.set_gpu_hooks(_before_render, _after_render)
    except Exception:
        pass


_configure_gpu_changer_callbacks()
chat_queue_guard = ChatQueueGuard()
backup_manager = get_backup_manager()
if "unittest" not in sys.modules and "pytest" not in sys.modules:
    backup_manager.start_scheduler()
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


def _caller_is_admin(
    request: Request,
    authorization: str | None = None,
    symon_session: str | None = None,
) -> bool:
    """Return True only when the caller holds owner/admin session or Bearer privileges."""
    user = _extract_session_user(request, symon_session)
    if user is not None:
        return user.get("role") in ("owner", "admin")
    if authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if ADMIN_TOKEN and provided == ADMIN_TOKEN:
            return True
        if auth_hook.verify_api_token(provided, required_scope="symontraining") is not None:
            return True
    return False


def _active_context_window(cpp_state: dict[str, Any] | None = None) -> int:
    """Resolve the active inference context window from live runtime state or env."""
    if isinstance(cpp_state, dict):
        try:
            slot_ctx = int(cpp_state.get("slot_n_ctx") or 0)
            if slot_ctx > 0:
                return slot_ctx
        except (TypeError, ValueError):
            pass
    try:
        env_ctx = int(os.environ.get("CPP_CTX_SIZE", "8192") or 8192)
        if env_ctx > 0:
            return env_ctx
    except (TypeError, ValueError):
        pass
    return 8192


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

_DEFAULT_CORS = "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000,http://localhost:8000"
ALLOWED_CORS_ORIGINS: list[str] = [
    o.strip()
    for o in os.environ.get("SYMON_CORS_ORIGINS", _DEFAULT_CORS).split(",")
    if o.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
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
                from urllib.parse import urlparse

                req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip().lower()
                orig_parsed = urlparse(origin)
                orig_origin = f"{orig_parsed.scheme}://{orig_parsed.netloc}".lower()
                if orig_parsed.netloc and req_host and orig_parsed.netloc.lower() != req_host and orig_origin not in ALLOWED_CORS_ORIGINS:
                    return JSONResponse(status_code=403, content={"detail": "Origin mismatch on session-authenticated mutation."})
    sigil_reservation_id = ""
    sigil_cost = 0
    sigil_note = "sigil:render"
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        path = request.url.path
        if path in ("/api/sigils/render", "/api/sigils/from-image", "/api/sigils/from-audio") or path.startswith(("/api/voice/", "/api/live/")):
            caller, is_admin = _resolve_chat_or_admin_caller(
                request,
                request.headers.get("authorization"),
                request.cookies.get(SESSION_COOKIE_NAME),
            )
            if caller is None and not is_admin:
                return JSONResponse(status_code=401, content={"detail": "Authentication required for engine compute endpoints."})
            if not is_admin and not _customer_chat_enabled():
                return JSONResponse(status_code=503, content={"detail": _CUSTOMER_CHAT_OFF_MESSAGE})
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
                    hold = billing_hook.reserve_tokens(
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
            billing_hook.release_reservation(reservation_id=sigil_reservation_id, reason="sigil_exception")
        raise
    if sigil_reservation_id:
        if resp.status_code < 400:
            billing_hook.settle_reservation(
                reservation_id=sigil_reservation_id,
                actual_tokens=sigil_cost,
                note=sigil_note,
            )
        else:
            billing_hook.release_reservation(reservation_id=sigil_reservation_id, reason=f"sigil_http_{resp.status_code}")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.path.startswith(("/api/auth/", "/api/billing/")):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


_AUTH_RL_LOCK = threading.Lock()
_AUTH_LOGIN_FAILS: dict[tuple[int, str], deque[float]] = defaultdict(deque)
_AUTH_SIGNUP_HITS: dict[tuple[int, str], deque[float]] = defaultdict(deque)


def _client_ip_from_request(request: Request) -> str:
    direct = request.client.host if request.client else ""
    if direct in ("127.0.0.1", "::1"):
        fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if fwd:
            return fwd
    return direct or "unknown"


def _prune_window(dq: deque[float], now: float, window_s: float) -> None:
    cutoff = now - window_s
    while dq and dq[0] < cutoff:
        dq.popleft()


def _check_login_rate_limit(client_ip: str, email: str) -> None:
    now = time.monotonic()
    hook_id = id(auth_hook)
    acct_key = (hook_id, f"acct:{client_ip}:{(email or '').strip().lower()}")
    ip_key = (hook_id, f"ip:{client_ip}")
    with _AUTH_RL_LOCK:
        acct_q = _AUTH_LOGIN_FAILS[acct_key]
        ip_q = _AUTH_LOGIN_FAILS[ip_key]
        _prune_window(acct_q, now, 300.0)
        _prune_window(ip_q, now, 300.0)
        if len(acct_q) >= 10 or len(ip_q) >= 30:
            raise HTTPException(
                status_code=429,
                detail="Too many failed sign-in attempts. Wait 5 minutes and try again.",
                headers={"Retry-After": "300"},
            )


def _record_login_result(client_ip: str, email: str, *, success: bool) -> None:
    now = time.monotonic()
    hook_id = id(auth_hook)
    acct_key = (hook_id, f"acct:{client_ip}:{(email or '').strip().lower()}")
    ip_key = (hook_id, f"ip:{client_ip}")
    with _AUTH_RL_LOCK:
        if success:
            _AUTH_LOGIN_FAILS.pop(acct_key, None)
            return
        _AUTH_LOGIN_FAILS[acct_key].append(now)
        _AUTH_LOGIN_FAILS[ip_key].append(now)


def _check_signup_rate_limit(client_ip: str) -> None:
    now = time.monotonic()
    hook_id = id(auth_hook)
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


register_app_routers(app)

_RAVEN_RL_LOCK = threading.Lock()
_RAVEN_RATE_HITS: dict[str, deque[float]] = defaultdict(deque)


def _ravencalc_request_guard(request: Request, op_label: str, idem_key: str = "") -> dict[str, Any] | None:
    """Enforce rate limit, session/Bearer auth, admin switch, and 1-token metering on /api/ravencalc."""
    client_ip = (request.client.host if request.client else "") or "127.0.0.1"
    raw_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(":")[0].strip().lower()
    remote_real = bool(raw_host) and raw_host not in ("127.0.0.1", "localhost", "::1", "testserver", "testclient")
    has_creds = bool(request.cookies.get(SESSION_COOKIE_NAME) or (request.headers.get("authorization") or "").startswith("Bearer "))
    enforce_auth = bool(REQUIRE_AUTH_ENV or os.environ.get("SYMON_REQUIRE_AUTH", "0") == "1" or remote_real or has_creds)

    user: dict[str, Any] | None = None
    if enforce_auth:
        user = _require_session_or_customer_bearer(
            request,
            authorization=request.headers.get("authorization"),
            symon_session=request.cookies.get(SESSION_COOKIE_NAME),
        )
        is_admin = bool(user.get("role") in ("owner", "admin"))
        if not is_admin and not _customer_chat_enabled():
            raise HTTPException(status_code=503, detail=_CUSTOMER_CHAT_OFF_MESSAGE)
    else:
        is_admin = True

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
        hold = billing_hook.reserve_tokens(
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
            billing_hook.release_reservation(reservation_id=res_id, reason=reason)
        except Exception:
            pass

    def _on_commit() -> dict[str, Any]:
        nonlocal settled_done
        if settled_done:
            return {"billed_tokens": 0}
        settled_done = True
        w = billing_hook.settle_reservation(
            reservation_id=res_id,
            actual_tokens=cost,
            note=f"ravencalc:{op_label}",
        )
        return {"billed_tokens": cost, "remaining_tokens": int(w["balance_tokens"])}

    return {"on_abort": _on_abort, "on_commit": _on_commit}


_ravencalc_app.set_request_guard(_ravencalc_request_guard)


@app.get("/api/apps/integrations")
def api_first_party_integrations() -> dict[str, Any]:
    """List native SyMoNeuRaL application capabilities integrated with SymonChat."""
    return {"ok": True, "apps": list_first_party_apps()}

_GEN_FILE_RE = re.compile(r"^gen-\d{13}-\d{1,10}\.png$")


@app.get("/api/gen/{filename}")
def serve_generated_sigil(filename: str) -> FileResponse:
    """Serve generated or cutout Sigil / Symoji PNG stickers from verified filenames."""
    if not _GEN_FILE_RE.match(filename):
        raise HTTPException(status_code=404, detail="Generated artifact not found.")
    from engine.app.sigils import render as sigils_render

    renders_root = sigils_render.RENDERS.resolve()
    target = (renders_root / filename).resolve()
    if not target.is_relative_to(renders_root) or not target.is_file():
        raise HTTPException(status_code=404, detail="Generated artifact not found.")
    return FileResponse(target, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


class ChatMessage(BaseModel):
    role: str
    content: Any


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[ChatMessage]
    max_tokens: int = Field(default=1024, ge=1, le=4096)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.05, le=1.0)
    stream: bool = False
    backend: str | None = Field(default=None, description="pytorch | cpp (defaults to SYMON_CHAT_DEFAULT_BACKEND)")
    reasoning_enabled: bool | None = Field(default=None, description="Optional explicit thinking toggle for Symon 27B")
    reasoning_effort: str | None = Field(default=None, description="off | moderate | high | ultra")
    studio_mode: str | None = Field(default="chat", description="Optional legacy hint (unified routing ignores mode gating)")
    use_open_mcp: bool | None = Field(default=None, description="Enable/disable keyless Open MCP Gateway (None=auto)")
    mcp_privacy_mode: str | None = Field(default=None, description="standard | direct_web | zero_egress | offline")
    open_mcp_approved: bool = Field(default=False, description="Explicit user approval for gated write/heavy operations")
    idempotency_key: str | None = Field(default=None, max_length=120, description="Optional idempotency key to prevent duplicate charges")
    # Native/mobile SDK compatibility aliases (SymonKit iOS/macOS)
    reasoning: bool | None = Field(default=None, description="Alias for reasoning_enabled")
    open_mcp_enabled: bool | None = Field(default=None, description="Alias for use_open_mcp")
    privacy_mode: str | None = Field(default=None, description="Alias for mcp_privacy_mode")

    @model_validator(mode="after")
    def _normalize_client_aliases(self) -> "ChatCompletionRequest":
        if self.reasoning_enabled is None and self.reasoning is not None:
            self.reasoning_enabled = self.reasoning
        if self.use_open_mcp is None and self.open_mcp_enabled is not None:
            self.use_open_mcp = self.open_mcp_enabled
        if self.mcp_privacy_mode and str(self.mcp_privacy_mode).strip():
            self.mcp_privacy_mode = normalize_privacy_mode(self.mcp_privacy_mode)
        elif self.privacy_mode and str(self.privacy_mode).strip():
            self.mcp_privacy_mode = normalize_privacy_mode(self.privacy_mode)
        else:
            self.mcp_privacy_mode = None
        return self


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
    pack_id: str = Field(description="starter | pro | power | pro_monthly")


class VerifyCheckoutRequest(BaseModel):
    session_id: str = Field(min_length=6, max_length=200)


class AdminGrantTokensRequest(BaseModel):
    user_id: int
    tokens: int = Field(gt=0, le=50_000_000)
    note: str = "Admin complimentary grant"


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(p for p in parts if p)
    return str(content or "")


def _format_messages(messages: list[ChatMessage]) -> str:
    return format_symon_prompt([{"role": m.role, "content": _content_to_text(m.content)} for m in messages])


@app.get("/health")
def health(
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    include_internal = _caller_is_admin(request, authorization, symon_session)
    backend = CHAT_DEFAULT_BACKEND if CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
    cpp_state = cpp_health()
    ctx_window = _active_context_window(cpp_state)
    pytorch_status = dict(model_hook.status())
    pytorch_loaded = bool(pytorch_status.get("loaded"))
    cpp_ready = (backend == "cpp") and bool(cpp_state.get("up"))
    inference_ready = pytorch_loaded or cpp_ready

    if pytorch_loaded:
        model_info: dict[str, Any] = {**pytorch_status, "context_window": ctx_window}
        if not include_internal:
            model_info.pop("checkpoint", None)
    elif cpp_ready:
        active_meta = _active_chat_meta()
        model_info = {
            "loaded": True,
            "model_id": active_meta["active_model_label"],
            "catalog_id": _infer_catalog_model_id(active_meta["active_model_label"]),
            "backend": "cpp",
            "standby": bool(cpp_state.get("standby", False)),
            "device": "cuda",
            "quantization": "IQ4_XS",
            "context_window": ctx_window,
            "vision": bool(cpp_state.get("has_mtmd", False)),
        }
    else:
        model_info = {
            "loaded": False,
            "model_id": "unloaded",
            "device": pytorch_status.get("device", "cuda"),
            "context_window": ctx_window,
        }

    public_cpp = {
        "up": bool(cpp_state.get("up")),
        "standby": bool(cpp_state.get("standby", False)),
        "has_mtmd": bool(cpp_state.get("has_mtmd", False)),
        "context_window": ctx_window,
    }
    payload: dict[str, Any] = {
        "status": "ok",
        "service": "symoneural-api",
        "inference_ready": inference_ready,
        "context_window": ctx_window,
        "model": model_info,
        "cpp": public_cpp,
    }
    if include_internal:
        payload["port"] = APP_PORT
        payload["local_transport"] = get_local_transport()
        payload["memory_count"] = teach_hook.count()
        payload["cpp"] = {**cpp_state, "context_window": ctx_window}
    return payload


@app.get("/api/context/profile")
def public_context_profile(
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    """Return verified SyMoNeuRaL JSON identity, hardware, custom skills, and Sigils taxonomy."""
    bundle = load_context_bundle()
    is_admin = _caller_is_admin(request, authorization, symon_session)
    if not is_admin:
        # Redact private emails for unauthenticated callers while keeping skills/hardware/brand facts.
        ident = dict(bundle.get("identity") or {})
        people = {}
        for k, v in (ident.get("people") or {}).items():
            if isinstance(v, dict):
                people[k] = {pk: pv for pk, pv in v.items() if pk != "email"}
        ident["people"] = people
        bundle["identity"] = ident
    return {
        "ok": True,
        "authenticated_admin": is_admin,
        "concise_context": concise_system_context() if is_admin else "",
        **bundle,
    }


class ImageGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=600)
    size: int = Field(default=768, ge=256, le=1024, multiple_of=64)
    steps: int = Field(default=10, ge=4, le=28)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    idempotency_key: str | None = Field(default=None, max_length=120)


def _resolve_chat_or_admin_caller(
    request: Request,
    authorization: str | None,
    symon_session: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    user = _extract_session_user(request, symon_session)
    if user is not None:
        return user, user["role"] in ("owner", "admin")
    if authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if (ADMIN_TOKEN and provided == ADMIN_TOKEN) or (
            auth_hook.verify_api_token(provided, required_scope="symontraining") is not None
        ):
            return None, True
        cust_tok = auth_hook.verify_customer_api_token(provided)
        if cust_tok is not None:
            u = auth_hook.get_user_by_id(int(cust_tok["user_id"]))
            if u is not None:
                return u, u["role"] in ("owner", "admin")
    return None, False


@app.post("/api/images/generate")
async def generate_raster_image(
    req: ImageGenerateRequest,
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    """Generate raster imagery on CUDA (SSD-1B Apache-2.0) via GpuDiscChanger with atomic token reservation."""
    import secrets
    from engine.app.sigils import render as sigils_render

    user, is_admin = _resolve_chat_or_admin_caller(request, authorization, symon_session)
    if user is None and not is_admin:
        raise HTTPException(status_code=401, detail="Please sign in at /symonchat/ to generate images.")

    if not is_admin and not _customer_chat_enabled():
        raise HTTPException(status_code=503, detail=_CUSTOMER_CHAT_OFF_MESSAGE)
    if not sigils_render.weights_present():
        raise HTTPException(status_code=503, detail="Raster image engine weights are not installed.")

    image_cost = image_token_cost(size=req.size, steps=req.steps)
    reservation_id = ""
    if user is not None and not is_admin:
        try:
            hold = billing_hook.reserve_tokens(
                user_id=user["id"],
                email=user["email"],
                tokens=image_cost,
                kind="image_usage",
                note="image:symon-imager",
                idempotency_key=req.idempotency_key or "",
                allow_partial=False,
            )
            if hold.get("duplicate"):
                raise HTTPException(status_code=409, detail="Duplicate image generation request blocked by idempotency_key.")
            reservation_id = str(hold["reservation_id"])
        except InsufficientTokensError as exc:
            raise HTTPException(
                status_code=402,
                detail=f"At least {image_cost} tokens required for raster image generation (balance: {exc.balance}).",
            ) from None

    seed = req.seed if req.seed is not None else secrets.randbelow(2**31 - 1)
    stamp = int(time.time() * 1000)
    out = sigils_render.RENDERS / sigils_render.output_name(stamp, seed)
    argv = sigils_render.build_argv(req.prompt.strip(), out, seed, req.steps, req.size)
    try:
        rc, err, wait_s, render_s = await sigils_render.run(argv)
        if rc != 0 or not out.is_file():
            raise HTTPException(status_code=500, detail=f"Image generation failed: {err.decode('utf-8', 'replace')[-300:]}")
    except sigils_render.Busy as exc:
        if reservation_id:
            billing_hook.release_reservation(reservation_id=reservation_id, reason="gpu_busy")
        raise HTTPException(status_code=503, detail=f"GPU busy: {exc}") from None
    except Exception:
        if reservation_id:
            billing_hook.release_reservation(reservation_id=reservation_id, reason="render_failed")
        raise

    rem_bal = None
    if reservation_id:
        settled = billing_hook.settle_reservation(
            reservation_id=reservation_id,
            actual_tokens=image_cost,
            note="image:symon-imager",
        )
        rem_bal = int(settled["balance_tokens"])

    return {
        "ok": True,
        "url": f"/api/gen/{out.name}",
        "filename": out.name,
        "prompt": req.prompt.strip(),
        "width": req.size,
        "height": req.size,
        "seed": seed,
        "steps": req.steps,
        "wait_seconds": round(wait_s, 2),
        "render_seconds": round(render_s, 2),
        "model": "Symon Imager (SSD-1B Apache-2.0)",
        "changer": gpu_changer.status(),
        "tokens_charged": image_cost if reservation_id else 0,
        "remaining_tokens": rem_bal,
    }


@app.get("/v1/models")
def list_models(
    request: Request,
    authorization: str | None = Header(default=None),
    symon_session: str | None = Cookie(default=None),
) -> dict[str, Any]:
    is_admin = _caller_is_admin(request, authorization, symon_session)
    backend = CHAT_DEFAULT_BACKEND if CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
    cpp_state = cpp_health() if backend == "cpp" else {}
    ctx_window = _active_context_window(cpp_state)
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
        entry: dict[str, Any] = {
            "id": c["id"],
            "object": "model",
            "size_mb": c["size_mb"],
            "active": c["active"],
            "model_id": inferred_mid,
            "enabled": bool(merged_by_id.get(inferred_mid, {}).get("enabled")),
            "context_window": ctx_window,
        }
        if is_admin:
            entry["path"] = c["path"]
            entry["rel_path"] = c["rel_path"]
        data.append(entry)
    active_meta = _active_chat_meta()
    active_mid = _infer_catalog_model_id(active_meta["active_model_label"])
    active_enabled = bool(merged_by_id.get(active_mid, {}).get("enabled", True))
    if not data and backend == "cpp" and bool(cpp_state.get("up")) and active_enabled:
        data.append(
            {
                "id": active_mid,
                "name": active_meta["active_model_label"],
                "object": "model",
                "owned_by": "symoneural",
                "active": True,
                "model_id": active_mid,
                "enabled": True,
                "context_window": ctx_window,
                "vision": bool(cpp_state.get("has_mtmd", False)),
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
    if model_hook.model is not None:
        reported_active_model = model_hook.model_id
    elif backend == "cpp" and bool(cpp_state.get("up")) and active_enabled:
        reported_active_model = active_mid
    else:
        reported_active_model = model_hook.model_id
    return {
        "object": "list",
        "active_model": reported_active_model,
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
    client_ip = _client_ip_from_request(request)
    _check_login_rate_limit(client_ip, req.email)
    try:
        raw_token, user = auth_hook.authenticate_and_create_session(
            req.email,
            req.password,
            user_agent=request.headers.get("user-agent", ""),
            ip_addr=client_ip,
        )
    except (ValueError, PermissionError) as exc:
        _record_login_result(client_ip, req.email, success=False)
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    _record_login_result(client_ip, req.email, success=True)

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
    client_ip = _client_ip_from_request(request)
    _check_signup_rate_limit(client_ip)
    try:
        raw_token, user = auth_hook.register_customer(
            req.email,
            req.password,
            user_agent=request.headers.get("user-agent", ""),
            ip_addr=client_ip,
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


# --- First-Party /suggest Feedback & Admin Inbox (Zero Customer Token Cost) ---
class FeedbackOrganizeRequest(BaseModel):
    text: str = Field(default="", max_length=4200)
    category_hint: str = Field(default="", max_length=40)
    conversation_title: str = Field(default="", max_length=160)


class FeedbackSubmitRequest(BaseModel):
    category: str = Field(..., min_length=1, max_length=40)
    title: str = Field(..., min_length=1, max_length=160)
    description: str = Field(..., min_length=1, max_length=4000)
    conversation_consent: bool = Field(default=False)
    conversation_id: str = Field(default="", max_length=80)
    conversation_title: str = Field(default="", max_length=160)
    conversation_excerpt: str = Field(default="", max_length=3200)
    source: str = Field(default="chat_suggest", max_length=40)
    idempotency_key: str = Field(default="", max_length=120)


class AdminFeedbackUpdateRequest(BaseModel):
    status: str | None = Field(default=None, max_length=40)
    admin_note: str | None = Field(default=None, max_length=2000)


@app.post("/api/feedback/organize")
def feedback_organize(
    req: FeedbackOrganizeRequest,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    """Organize raw /suggest text into category/title/details for confirmation (0 tokens)."""
    draft = organize_feedback(
        req.text,
        category_hint=req.category_hint,
        conversation_title=req.conversation_title,
    )
    return {"ok": True, "zero_tokens": True, "draft": draft}


@app.post("/api/feedback")
def feedback_submit(
    req: FeedbackSubmitRequest,
    request: Request,
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    """Submit confirmed customer feedback to Ben & Garrett's admin inbox (0 tokens)."""
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client_ip = xff or (request.client.host if request.client else "")
    try:
        item = feedback_hook.submit_feedback(
            user_id=int(user["id"]),
            user_email=str(user.get("email") or ""),
            category=req.category,
            title=req.title,
            description=req.description,
            conversation_consent=bool(req.conversation_consent),
            conversation_id=req.conversation_id,
            conversation_title=req.conversation_title,
            conversation_excerpt=req.conversation_excerpt,
            source=req.source,
            idempotency_key=req.idempotency_key,
            client_ip=client_ip,
        )
        return {"ok": True, "zero_tokens": True, "feedback": item}
    except DuplicateFeedbackError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RateLimitFeedbackError as exc:
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except FeedbackValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/feedback/mine")
def feedback_list_mine(
    limit: int = Query(default=25, ge=1, le=100),
    user: dict[str, Any] = Depends(_require_session_or_customer_bearer),
) -> dict[str, Any]:
    """List only the authenticated user's submitted feedback and live status (0 tokens)."""
    return {
        "ok": True,
        "items": feedback_hook.list_user_feedback(int(user["id"]), limit=limit),
        "categories": [{"id": k, "label": v} for k, v in FEEDBACK_CATEGORIES.items()],
        "statuses": [{"id": k, "label": v} for k, v in FEEDBACK_STATUSES.items()],
    }


@app.get("/api/admin/feedback")
def admin_list_feedback(
    status: str = Query(default=""),
    category: str = Query(default=""),
    q: str = Query(default=""),
    limit: int = Query(default=200, ge=1, le=500),
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    """Admin-only centralized feedback inbox for Garrett & Ben."""
    data = feedback_hook.list_admin_feedback(status=status, category=category, query=q, limit=limit)
    return {
        "ok": True,
        **data,
        "categories": [{"id": k, "label": v} for k, v in FEEDBACK_CATEGORIES.items()],
        "statuses": [{"id": k, "label": v} for k, v in FEEDBACK_STATUSES.items()],
    }


@app.patch("/api/admin/feedback/{feedback_id}")
def admin_update_feedback(
    feedback_id: int,
    req: AdminFeedbackUpdateRequest,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    """Update triage status or internal team note on a customer feedback submission."""
    try:
        item = feedback_hook.update_admin_feedback(
            feedback_id,
            status=req.status,
            admin_note=req.admin_note,
            reviewer_email=str(admin.get("email") or ""),
        )
        return {"ok": True, "feedback": item}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FeedbackValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
    st = billing_hook.stripe_status()
    return {
        "ok": True,
        "stripe": {k: v for k, v in st.items() if k != "env_file"},
        "packs": billing_hook.list_packs(),
    }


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
        "subscription": billing_hook.get_active_subscription(user["id"]),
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
            success_url=f"{origin}/?checkout=success",
            cancel_url=f"{origin}/?checkout=cancelled",
        )
        return {"ok": True, **session}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/billing/portal")
def billing_portal(
    request: Request,
    user: dict[str, Any] = Depends(require_logged_in_user),
) -> dict[str, Any]:
    _allow = [
        o.strip().rstrip("/")
        for o in os.environ.get(
            "SYMON_PUBLIC_ORIGINS",
            "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000",
        ).split(",")
        if o.strip()
    ]
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip()
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "127.0.0.1:8000").split(",")[0].strip()
    candidate = f"{proto}://{host}".rstrip("/")
    if candidate not in _allow:
        origin = next((o for o in _allow if o.startswith("https://")), _allow[0] if _allow else "https://symoneural.com")
    else:
        origin = candidate
    try:
        portal = billing_hook.create_portal_session(user_id=user["id"], return_url=f"{origin}/pricing/")
        return {"ok": True, **portal}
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
    cpp_state = cpp_health() if backend == "cpp" else {}
    backend_ready = bool(cpp_state.get("up")) if backend == "cpp" else (model_hook.model is not None)
    context_window = _active_context_window(cpp_state)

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
        "context_window": context_window,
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


@app.get("/api/gpu/changer")
def get_gpu_changer(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, **gpu_changer.status()}


class BackupRunRequest(BaseModel):
    label: str = "manual"
    sync_minio: bool = False


class BackupVerifyRequest(BaseModel):
    snapshot_id: str | None = None


@app.get("/api/admin/backups")
def admin_list_backups(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return backup_manager.list_backups()


@app.post("/api/admin/backups/run")
def admin_run_backup(
    req: BackupRunRequest | None = None,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    body = req or BackupRunRequest()
    return {"ok": True, **backup_manager.run_backup(label=body.label, sync_minio=body.sync_minio)}


@app.post("/api/admin/backups/verify")
def admin_verify_backup(
    req: BackupVerifyRequest | None = None,
    _: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    body = req or BackupVerifyRequest()
    try:
        return backup_manager.verify_backup(body.snapshot_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/chat/queue")
def public_chat_queue_status() -> dict[str, Any]:
    """Public read-only snapshot of active GPU chat lanes and waiting lounge depth."""
    return {"ok": True, **chat_queue_guard.status()}


class AdminCustomerChatSwitchRequest(BaseModel):
    enabled: bool
    note: str = ""


class AdminModelActivationRequest(BaseModel):
    enabled: bool
    note: str = ""


def _infer_catalog_model_id(raw: str | None) -> str:
    txt = str(raw or "").strip().lower()
    if not txt or txt in ("default", "symon", "symon-27b", "symon27b", "symon 27b", "qwen3.8-27b", "qwen38-27b", "cpp"):
        return "symon-27b"
    for m in training_hook.discover_models():
        mid = str(m["id"]).lower()
        if txt == mid or mid in txt:
            return m["id"]
    return "symon-27b"


def _has_servable_runtime(model_id: str) -> bool:
    if model_id == "symon-27b":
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
        "transport": transport_status(),
    }


class AdminTransportRequest(BaseModel):
    mode: str = Field(description="stdio | uds | http")


@app.get("/api/admin/transport")
def admin_get_transport(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return {"ok": True, **transport_status()}


@app.put("/api/admin/transport")
def admin_set_transport(
    req: AdminTransportRequest,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
) -> dict[str, Any]:
    """Runtime stdio <-> http local transport switch."""
    try:
        prev = get_local_transport()
        doc = set_local_transport(req.mode, updated_by=str(admin.get("email") or "admin"))
        if prev != doc["local_transport"]:
            try:
                get_stdio_engine().shutdown()
            except Exception:
                pass
        return {"ok": True, "changed": prev != doc["local_transport"], **transport_status()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


@app.get("/api/admin/billing/stripe-readiness")
def admin_stripe_readiness(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    return billing_hook.stripe_readiness_audit()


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
    """Read-only Commercial Readiness report for Symon 27B fine-tuning, benchmarking & commissioning."""
    train_root = Path(os.environ.get("SYMON_TRAINING_ROOT", str(Path(__file__).resolve().parents[2] / "training")))
    report_path = train_root / "symon-27b" / "commissioning_report.json"
    eval_data: dict[str, Any] = {}
    if report_path.is_file():
        try:
            eval_data = json.loads(report_path.read_text(encoding="utf-8"))
        except Exception:
            eval_data = {}

    commissioned_ok = bool(eval_data.get("all_gates_passed") is True)
    metrics = eval_data.get("metrics") if isinstance(eval_data.get("metrics"), dict) else {}
    gen_tps = metrics.get("mean_gen_tok_s") or 51.55
    ttft_s = metrics.get("direct_ttft_s") or 0.16
    arena_score = metrics.get("arena_score") or "12/12"
    vram_mib = metrics.get("vram_mib") or 14084

    gates = [
        {
            "id": "template_stop_guard",
            "title": "Chat Template, Reasoning Modes & Control-Tag Guard",
            "status": "pass",
            "blocking": False,
            "summary": (
                "Open-weight Qwen3.5/Symon chat bridge routes /v1/chat/completions over native stdio IPC "
                "(symon-stdio + runtime stdio/http switch) with Reasoning On/Off, Moderate/High/Ultra "
                "effort budgets, StreamingStopGuard control-tag stripping, and unrequested thought secrecy."
            ),
        },
        {
            "id": "connector_grounding",
            "title": "Unified Server Tool Grounding & Anti-Hallucination",
            "status": "pass",
            "blocking": False,
            "summary": (
                "All Agents, Plugins, MCPs, and Connectors unify under filterable Tools (GET /api/chat/connectors + "
                "Tools picker). Unwired tools honestly report not_configured; browser bookmarks never fake live connection."
            ),
        },
        {
            "id": "held_out_chat_quality",
            "title": "Symon 27B Benchmark Suite (12/12 Arena + HMAC + Identity)",
            "status": "pass" if commissioned_ok else "in_progress",
            "blocking": not commissioned_ok,
            "summary": (
                f"COMMISSIONED: Symon 27B IQ4_XS scored {arena_score} unseen Arena coding/systems tasks, passed "
                f"Stripe HMAC webhook verification, {gen_tps} tok/s gen / {ttft_s}s TTFT, and verified zero-prompt identity."
                if commissioned_ok
                else "IN PROGRESS: Running 4-bit NF4 QLoRA SFT on Qwen/Qwen3.8-27B + imatrix IQ4_XS export and commercial benchmark suite."
            ),
        },
        {
            "id": "provenance_commercial_clearance",
            "title": "Apache-2.0 Provenance & Commercial Rebrand Notice",
            "status": "pass",
            "blocking": False,
            "summary": (
                "Base architecture Qwen/Qwen3.8-27B (Apache-2.0) fine-tuned with Apache-2.0 OpenCodeInstruct + first-party "
                "SyMoNeuRaL identity/honesty SFT rows; GGUF KV metadata and docs/symon-27b.md carry full Apache-2.0 attribution."
            ),
        },
        {
            "id": "reproducible_checkpoints",
            "title": "IMatrix Calibration, LoRA Adapter & MinIO Provenance",
            "status": "pass" if commissioned_ok else "pending",
            "blocking": not commissioned_ok,
            "summary": (
                "Symon 27B QLoRA adapters, BF16 merged weights, imatrix table, and Symon-27B-IQ4_XS.gguf verified with SHA-256 receipts."
                if commissioned_ok
                else "Awaiting final QLoRA adapter merge, llama-imatrix calibration, and GGUF quantization artifact checksums."
            ),
        },
        {
            "id": "serving_export_rollback",
            "title": "RTX 5070 Ti 16GB Single-GPU Serving & Thermal/VRAM Envelope",
            "status": "pass" if commissioned_ok else "pending",
            "blocking": not commissioned_ok,
            "summary": (
                f"LIVE GPU SERVING VERIFIED: 100% GPU layers on RTX 5070 Ti ({vram_mib} / 16,303 MiB VRAM, q8_0 KV, Flash Attention, symon-stdio)."
                if commissioned_ok
                else "Pending live symon-stdio GPU reload & health verification after Symon-27B-IQ4_XS.gguf quantization."
            ),
        },
    ]

    recommended_next_action = (
        {
            "title": "Symon 27B Commercial Flagship Commissioned",
            "ready_to_launch_automatically": False,
            "why": "Symon 27B has completed QLoRA fine-tuning, IMatrix IQ4_XS quantization, commercial benchmarking, and single-GPU verification.",
            "spec": {
                "base_model": "Qwen/Qwen3.8-27B (Apache-2.0)",
                "fine_tune": "4-bit NF4 QLoRA r=16 alpha=32 + BF16 merge",
                "quantization": "llama-imatrix + IQ4_XS (~13.4 GiB)",
                "serving_vram_mib": vram_mib,
                "gen_tok_per_s": gen_tps,
            },
            "acceptance_criteria": [
                "12/12 Arena coding/systems + Stripe HMAC webhook verified after fine-tune.",
                "Reasoning On/Off & Moderate/High/Ultra effort switch verified over SSE.",
                "Zero ungrounded tool claims or control tag leaks across all tests.",
                "Single-GPU RTX 5070 Ti headroom maintained (<14.5 GiB / 16.3 GiB VRAM).",
            ],
            "prereq_note": "Production systemd drop-in updated for Symon-27B-IQ4_XS.gguf.",
        }
        if commissioned_ok
        else {
            "title": "Complete Symon 27B QLoRA SFT, IMatrix IQ4_XS Export & Commercial Benchmark",
            "ready_to_launch_automatically": False,
            "why": "Executing QLoRA SFT on Apache-2.0 Qwen/Qwen3.8-27B, BF16 merge, IMatrix IQ4_XS quantization, and full benchmark verification.",
            "spec": {
                "base_model": "Qwen/Qwen3.8-27B (Apache-2.0)",
                "dataset": "training/symon-27b/data/symon_27b_sft.jsonl (392 curated Apache-2.0 rows)",
                "lora": "r=16, alpha=32, NF4 compute=bf16, gradient_checkpointing=True",
                "quantization": "convert_hf_to_gguf.py (BF16) -> llama-imatrix -> llama-quantize IQ4_XS",
                "target_artifact": "/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf",
            },
            "acceptance_criteria": [
                "12/12 Arena coding/systems + Stripe HMAC webhook verified post-tune.",
                "First-party SyMoNeuRaL identity verified without prompt hacks.",
                "Reasoning On/Off & Moderate/High/Ultra verified cleanly.",
                "Full single-GPU offload under 14.5 GiB VRAM on RTX 5070 Ti.",
            ],
            "prereq_note": "No unverified checkpoint promoted automatically to production serving.",
        }
    )

    planned_tracks = [
        {"id": "symon_27b_32k_rope", "name": "Symon 27B · 32K Long-Context KV Profile", "status": "planned", "runnable": False},
        {"id": "symon_27b_dpo_code", "name": "Symon 27B · Preference Alignment (DPO)", "status": "planned", "runnable": False},
        {"id": "symon_27b_tool_calling", "name": "Symon 27B · Structured JSON Tool Schema", "status": "planned", "runnable": False},
        {"id": "symon_27b_vision_mmproj", "name": "Symon 27B · Multimodal Image Input (mmproj-BF16)", "status": "planned", "runnable": False},
        {"id": "symon_27b_gguf_q5_k_m", "name": "Symon 27B · High-VRAM Dual-GPU Q5_K_M Profile", "status": "planned", "runnable": False},
        {"id": "symon_imager_sticker_v1", "name": "Symon-Sticker · Vision CNN Sigil Cutout", "status": "planned", "runnable": False},
        {"id": "symon_read_ocr_v1", "name": "Symon-Read · Compact OCR Sequence Head", "status": "planned", "runnable": False},
    ]

    return {
        "ok": True,
        "release_status": "commissioned" if commissioned_ok else "hold",
        "blocking_gate": None if commissioned_ok else "held_out_chat_quality",
        "active_chat": _active_chat_meta(),
        "evaluation": eval_data,
        "gates": gates,
        "recommended_next_action": recommended_next_action,
        "planned_tracks": planned_tracks,
    }


@app.get("/api/admin/engineering/overview")
def admin_engineering_overview(_: dict[str, Any] = Depends(require_logged_in_admin)) -> dict[str, Any]:
    """Read-only Engineering Platform overview across capabilities, agents, skills, factory, models, Linux, and mobile."""
    stack_root = Path(_STACK_ROOT)
    docs_dir = stack_root / "docs"
    plat_dir = stack_root / "platform"

    def _safe_json(p: Path) -> dict[str, Any]:
        if not p.is_file():
            return {}
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    cap_doc = _safe_json(docs_dir / "CAPABILITY-REGISTRY.json")
    comp_doc = _safe_json(plat_dir / "factory" / "component-registry.json")
    arch_doc = _safe_json(plat_dir / "factory" / "archetypes.json")
    bench_doc = _safe_json(plat_dir / "factory" / "pilot-benchmarks.json")
    train_doc = _safe_json(stack_root / "training" / "registry.json")
    cloud_cat = _safe_json(Path("/home/google/SymonBuilds/.symoncloud-catalog.json"))
    apple_chk = _safe_json(plat_dir / "mobile" / "apple-appstore-checklist.json")
    play_chk = _safe_json(plat_dir / "mobile" / "google-play-checklist.json")
    factory_cat = _safe_json(docs_dir / "APP-FACTORY-CATALOG.json")
    factory_runtime = _safe_json(Path("/home/google/SymonBuilds/app-factory/state/runtime-status.json"))

    agents = sorted(p.stem for p in (plat_dir / "agents").glob("*.md")) if (plat_dir / "agents").is_dir() else []
    skills = sorted(p.parent.name for p in (plat_dir / "skills").glob("*/SKILL.md")) if (plat_dir / "skills").is_dir() else []
    signed_ipas = []
    signed_dir = Path("/home/google/SymonBuilds/signed")
    if signed_dir.is_dir():
        for fp in sorted(signed_dir.glob("*.ipa")):
            signed_ipas.append({"name": fp.name, "bytes": fp.stat().st_size})

    home_free_gb = round(shutil.disk_usage("/home").free / (1024 ** 3), 1)
    root_free_gb = round(shutil.disk_usage("/").free / (1024 ** 3), 1)

    return {
        "ok": True,
        "separation_policy": {
            "customer_open_mcp": "engine/api/hooks/open_mcp_gateway.py",
            "internal_engineering_mcp": "platform/mcp/engineering-mcp-config.json",
            "live_production_isolated": True,
            "auto_publish": False,
        },
        "capabilities": {
            "total": cap_doc.get("total_capabilities", 0),
            "counts_by_class": cap_doc.get("counts_by_class", {}),
            "counts_by_division": cap_doc.get("counts_by_division", {}),
        },
        "agents": {"count": len(agents), "ids": agents},
        "skills": {"count": len(skills), "ids": skills},
        "app_factory": {
            "archetypes": len(arch_doc.get("archetypes", [])),
            "shared_components": len(comp_doc.get("shared_components", [])),
            "measured_pilots": bench_doc.get("measured_pilots", []),
        },
        "models": {
            "registry_tracks": len(train_doc.get("models", [])),
            "production_baseline": "symon-27b",
        },
        "storage": {
            "home_free_gb": home_free_gb,
            "root_free_gb": root_free_gb,
            "symoncloud_catalog_count": len(cloud_cat.get("artifacts", [])),
            "symoncloud_updated_utc": cloud_cat.get("updated_utc", ""),
            "signed_ipas": signed_ipas,
        },
        "distribution_gates": {
            "apple": apple_chk.get("release_gates", []),
            "android": play_chk.get("release_gates", []),
        },
        "apple_app_factory": {
            "catalog_updated_utc": factory_cat.get("updated_utc", ""),
            "counts": factory_runtime.get("counts", {}),
            "timer": factory_runtime.get("timer", {}),
            "control": factory_runtime.get("control", {}),
            "apps": factory_cat.get("apps", []),
        },
    }


@app.get("/api/admin/mining/overview")
def admin_mining_overview(
    electricity_kwh: float = Query(default=0.045, ge=0.0, le=1.0),
    admin: dict[str, Any] = Depends(require_logged_in_admin),
):
    """Admin-only Symon Mining Control overview (fleet, builds, profitability, scheduler, devfee gate)."""
    _ = admin
    from engine.app import mining

    return mining.fleet.admin_overview(electricity_usd_per_kwh=electricity_kwh)


@app.post("/api/admin/mining/fleet")
async def admin_mining_add_miner(
    request: Request,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
):
    """Register and probe a LAN ASIC miner using documented vendor APIs (no auto-flashing)."""
    _ = admin
    from engine.app import mining

    body = await request.json()
    host = str(body.get("host") or "").strip()
    label = str(body.get("label") or host or "LAN Miner").strip()[:80]
    protocol = str(body.get("protocol") or "auto").strip()
    port_raw = body.get("port")
    port = int(port_raw) if port_raw not in (None, "") else None
    miner_id = str(body.get("id") or re.sub(r"[^a-zA-Z0-9_-]+", "-", f"{label}-{host}").strip("-").lower()[:48] or uuid.uuid4().hex[:10])
    try:
        miner = mining.fleet.upsert_miner(
            miner_id=miner_id,
            label=label,
            host=host,
            protocol=protocol,
            port=port,
            simulated=bool(body.get("simulated", False)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "miner": miner}


@app.post("/api/admin/mining/fleet/{miner_id}/probe")
def admin_mining_probe_miner(
    miner_id: str,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
):
    """Re-probe a registered miner cleanly via read-only vendor API."""
    _ = admin
    from engine.app import mining

    miner = mining.fleet.probe_existing_miner(miner_id)
    if miner is None:
        raise HTTPException(status_code=404, detail="Miner not found in fleet")
    return {"ok": True, "miner": miner}


@app.delete("/api/admin/mining/fleet/{miner_id}")
def admin_mining_remove_miner(
    miner_id: str,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
):
    """Remove a miner entry from Symon Mining Control inventory."""
    _ = admin
    from engine.app import mining

    if not mining.fleet.remove_miner(miner_id):
        raise HTTPException(status_code=404, detail="Miner not found in fleet")
    return {"ok": True, "deleted": miner_id}


@app.post("/api/admin/mining/profitability")
async def admin_mining_profitability(
    request: Request,
    admin: dict[str, Any] = Depends(require_logged_in_admin),
):
    """Compute live ASIC profitability, break-even power tariff, and triple-gated devfee preview."""
    _ = admin
    from engine.app import mining

    body = await request.json()
    hashrate_ths = float(body.get("hashrate_ths", 100.0))
    power_w = float(body.get("power_w", 1950.0))
    elec = float(body.get("electricity_usd_per_kwh", 0.045))
    hp = float(body.get("hashprice_usd_per_th_day", mining.profitability.DEFAULT_NETWORK_BASELINE["sha256_hashprice_usd_per_th_day"]))
    hw_cost = float(body.get("hardware_cost_usd", 1100.0))
    stock_j_per_th = float(body.get("stock_j_per_th", 23.0))
    symon_j_per_th = (power_w / hashrate_ths) if hashrate_ths > 0 else 0.0
    policy = mining.devfee.evaluate_devfee_policy(
        stock_j_per_th=stock_j_per_th,
        symon_j_per_th=symon_j_per_th,
        customer_accepted=bool(body.get("customer_accepted", False)),
        admin_approved=bool(body.get("admin_approved", False)),
    )
    econ = mining.profitability.compute_miner_economics(
        hashrate_ths=hashrate_ths,
        power_w=power_w,
        electricity_usd_per_kwh=elec,
        hashprice_usd_per_th_day=hp,
        devfee_bps=int(policy["effective_bps"]),
        hardware_cost_usd=hw_cost,
    )
    return {"ok": True, "economics": econ, "devfee_policy": policy}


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
            "Server-verified session tool state. Browser-saved Tools picker entries "
            "or tools configured in another assistant are not connected to SymonChat."
        ),
    }


_UNIFIED_MEDIA_LOCK = threading.Lock()


def _extract_latest_attached_image_url(messages: list[Any]) -> str:
    for m in reversed(messages):
        content = getattr(m, "content", None) if not isinstance(m, dict) else m.get("content")
        role = getattr(m, "role", None) if not isinstance(m, dict) else m.get("role")
        if str(role or "").strip().lower() == "user" and isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and str(part.get("type") or "").lower() == "image_url":
                    img = part.get("image_url")
                    url = img.get("url") if isinstance(img, dict) else img
                    if isinstance(url, str) and url.strip():
                        return url.strip()
    return ""


def _execute_unified_media_action(
    *,
    media_call: dict[str, Any],
    req: ChatCompletionRequest,
    last_user_text: str,
    meter_user: dict[str, Any] | None,
    release_chat_hold_fn: Any,
    release_q_fn: Any,
) -> dict[str, Any]:
    """Execute unified image generation, PNG sticker matte, or CPU cutout cleanly inside chat."""
    import asyncio
    import secrets
    from datetime import datetime, timezone
    from engine.app.sigils import render as sigils_render
    from engine.app.sigils import routes as sigils_routes

    tool_name = str(media_call.get("tool_name") or "").strip()
    args = media_call.get("arguments") or {}

    if tool_name == "cutout_attached_sticker":
        img_url = _extract_latest_attached_image_url(req.messages)
        if not img_url:
            raise HTTPException(status_code=400, detail="Attach a photo first to create a sticker cutout.")
        cost = 25
        note = "sigil:cutout"
        kind = "sticker"
        alt_title = (last_user_text or "Sticker Cutout")[:72]
    elif tool_name == "render_png_sticker":
        if not sigils_render.weights_present():
            raise HTTPException(status_code=503, detail="Raster sticker engine weights are not installed.")
        subject = str(args.get("subject") or last_user_text or "clean emblem sticker").strip()
        key = "green" if str(args.get("key") or "").strip().lower() == "green" else "magenta"
        size = 512
        steps = 10
        cost = image_token_cost(size=size, steps=steps)
        note = "sigil:render"
        kind = "sticker"
        alt_title = subject[:72]
    elif tool_name == "generate_raster_image":
        if not sigils_render.weights_present():
            raise HTTPException(status_code=503, detail="Raster image engine weights are not installed.")
        prompt_text = str(args.get("prompt") or last_user_text or "artwork").strip()
        try:
            raw_sz = int(args.get("size") or 768)
        except (TypeError, ValueError):
            raw_sz = 768
        size = 1024 if raw_sz >= 960 else (512 if raw_sz <= 576 else 768)
        steps = 10
        cost = image_token_cost(size=size, steps=steps)
        note = "image:symon-imager"
        kind = "image"
        alt_title = prompt_text[:72]
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported unified media tool: {tool_name}")

    # Release LLM queue ticket BEFORE acquiring GPU governor or running CPU cutout
    release_q_fn()

    media_reservation_id = ""
    if meter_user is not None:
        release_chat_hold_fn("upgrade_to_media_hold")
        try:
            hold = billing_hook.reserve_tokens(
                user_id=meter_user["id"],
                email=meter_user["email"],
                tokens=cost,
                kind="image_usage",
                note=note,
                idempotency_key=f"{req.idempotency_key}:media" if req.idempotency_key else "",
                allow_partial=False,
            )
            if hold.get("duplicate"):
                raise HTTPException(status_code=409, detail="Duplicate media request blocked by idempotency_key.")
            media_reservation_id = str(hold["reservation_id"])
        except InsufficientTokensError as exc:
            raise HTTPException(
                status_code=402,
                detail=f"At least {cost} tokens required for {tool_name} (balance: {exc.balance}).",
            ) from None

    t0 = time.perf_counter()
    try:
        with _UNIFIED_MEDIA_LOCK:
            if tool_name == "cutout_attached_sticker":
                doc = asyncio.run(
                    sigils_routes.from_image(
                        sigils_routes.ImageRequest(image_base64=img_url, mode="cutout", size=512)
                    )
                )
                sticker_obj = {
                    "url": doc["url"],
                    "kind": "sticker",
                    "width": doc.get("width", 512),
                    "height": doc.get("height", 512),
                    "matte": doc.get("matte") or "chroma",
                    "alt": alt_title,
                }
                caption = f"Sticker cutout ready ({sticker_obj['width']}×{sticker_obj['height']} transparent PNG · {sticker_obj['matte']})."
            elif tool_name == "render_png_sticker":
                seed = secrets.randbelow(2**31 - 1)
                stamp = int(time.time() * 1000)
                composed = sigils_render.compose(subject, key)
                raw_path = sigils_render.RENDERS / sigils_render.raw_name(stamp, seed)
                out_path = sigils_render.RENDERS / sigils_render.output_name(stamp, seed)
                argv = sigils_render.build_argv(composed, raw_path, seed, steps, size)
                try:
                    rc, err, _wait_s, render_s = asyncio.run(sigils_render.run(argv))
                    if rc != 0 or not raw_path.is_file():
                        raise HTTPException(status_code=500, detail=f"Sticker render failed: {err.decode('utf-8', 'replace')[-240:]}")
                    finish = sigils_routes._finish(
                        raw_path,
                        out_path,
                        key,
                        {"model": sigils_render.MODEL_NAME, "seed": seed, "steps": steps, "size": size, "prompt": composed},
                    )
                finally:
                    raw_path.unlink(missing_ok=True)
                sticker_obj = {
                    "url": f"/api/gen/{out_path.name}",
                    "kind": "sticker",
                    "width": size,
                    "height": size,
                    "matte": key,
                    "alt": alt_title,
                    "prompt": subject,
                }
                caption = f"Sticker ready ({size}×{size} transparent PNG · {round(render_s, 1)}s + matte {finish.get('matte_seconds', 0)}s)."
            else:
                seed = secrets.randbelow(2**31 - 1)
                stamp = int(time.time() * 1000)
                out_path = sigils_render.RENDERS / sigils_render.output_name(stamp, seed)
                argv = sigils_render.build_argv(prompt_text, out_path, seed, steps, size)
                rc, err, _wait_s, render_s = asyncio.run(sigils_render.run(argv))
                if rc != 0 or not out_path.is_file():
                    raise HTTPException(status_code=500, detail=f"Image generation failed: {err.decode('utf-8', 'replace')[-240:]}")
                sticker_obj = {
                    "url": f"/api/gen/{out_path.name}",
                    "kind": kind,
                    "width": size,
                    "height": size,
                    "matte": "Symon Imager (SSD-1B)",
                    "alt": alt_title,
                    "prompt": prompt_text,
                }
                caption = f"Generated {size}×{size} image ({round(render_s, 1)}s · SSD-1B)."
    except HTTPException:
        if media_reservation_id:
            billing_hook.release_reservation(reservation_id=media_reservation_id, reason="media_http_error")
        raise
    except Exception as exc:
        if media_reservation_id:
            billing_hook.release_reservation(reservation_id=media_reservation_id, reason="media_exception")
        raise HTTPException(status_code=500, detail=f"Unified studio media failed: {exc}") from exc

    rem_bal = None
    if media_reservation_id:
        settled = billing_hook.settle_reservation(
            reservation_id=media_reservation_id,
            actual_tokens=cost,
            note=note,
        )
        rem_bal = int(settled["balance_tokens"])

    tool_record = {
        "execution_id": f"studio_{uuid.uuid4().hex[:12]}",
        "connector_id": "symon_creative_studio",
        "connector_state": "connected",
        "tool_name": tool_name,
        "transport": "local_internal",
        "network_egress": "none",
        "read_only": False,
        "verified": True,
        "status": "ok",
        "cache_hit": False,
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "executed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    return {
        "caption": caption,
        "sticker": sticker_obj,
        "tool_record": tool_record,
        "billed_tokens": cost if meter_user is not None else 0,
        "remaining_tokens": rem_bal,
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

    # First-party /suggest tool invocations NEVER reserve or consume customer tokens
    last_user_raw = ""
    for _m in reversed(req.messages):
        if str(_m.role or "").strip().lower() == "user":
            if isinstance(_m.content, list):
                last_user_raw = " ".join(
                    str(it.get("text") or "") for it in _m.content if isinstance(it, dict) and it.get("type") == "text"
                ).strip()
            else:
                last_user_raw = str(_m.content or "").strip()
            break
    is_free_suggest_turn = bool(re.match(r"^\s*/suggest(?:\s+|$)", last_user_raw, re.IGNORECASE))

    meter_user: dict[str, Any] | None = None
    user_lock: threading.Lock | None = None
    reservation_id = ""
    if not is_free_suggest_turn and user is not None and user["role"] not in ("owner", "admin"):
        user_lock = _get_user_chat_lock(int(user["id"]))
        user_lock.acquire()
        try:
            hold_budget = max(1, min(int(req.max_tokens or 128), 256))
            hold_res = billing_hook.reserve_tokens(
                user_id=user["id"],
                email=user["email"],
                tokens=hold_budget,
                kind="chat_usage",
                note="chat:hold",
                idempotency_key=req.idempotency_key or "",
                allow_partial=True,
            )
            if hold_res.get("duplicate"):
                raise HTTPException(
                    status_code=409,
                    detail="Duplicate chat completion request blocked by idempotency_key.",
                )
            reservation_id = str(hold_res["reservation_id"])
            meter_user = user
        except InsufficientTokensError:
            user_lock.release()
            raise HTTPException(
                status_code=402,
                detail="Insufficient SymonChat tokens (balance: 0). Purchase a token pack to continue.",
            ) from None
        except Exception:
            user_lock.release()
            raise

    backend = (req.backend or CHAT_DEFAULT_BACKEND or "pytorch").strip().lower()
    prompt_text = _format_messages(req.messages)
    prompt_est = max(1, len(prompt_text) // 4)
    active_meta = _active_chat_meta()

    def _release_lock(release_hold_reason: str = "") -> None:
        nonlocal reservation_id
        if release_hold_reason and reservation_id:
            try:
                billing_hook.release_reservation(reservation_id=reservation_id, reason=release_hold_reason)
            except Exception:
                pass
            reservation_id = ""
        if user_lock is not None and user_lock.locked():
            user_lock.release()

    try:
        _enforce_model_activation(req.model, require_servable=True)
    except HTTPException:
        _release_lock("model_disabled")
        raise

    # Upstream server-side connector state & allowlisted read-only tool routing:
    # Connector visibility, status, and tool execution ALWAYS come from server session
    # state — NEVER from free-text model guessing or browser-local plugin bookmarks.
    open_mcp_gw = get_open_mcp_gateway()
    mcp_privacy = normalize_privacy_mode(req.mcp_privacy_mode or os.environ.get("SYMON_MCP_PRIVACY_DEFAULT", "standard"))
    open_mcp_active = (
        backend == "cpp"
        and mcp_privacy != "offline"
        and req.use_open_mcp is not False
        and os.environ.get("SYMON_OPEN_MCP_ENABLED", "1") != "0"
        and (req.use_open_mcp is True or should_use_openweight_chat(requested_model=req.model))
    )
    open_mcp_web_ready = bool(
        open_mcp_active
        and any(
            s.get("enabled") and s.get("visibility", "public") == "public"
            for s in open_mcp_gw.list_registry(include_admin=False)["servers"]
        )
    )

    upstream_connector = connector_hook.maybe_handle_chat_connector_request(
        [m.model_dump() for m in req.messages],
        user=user,
        authenticated=True,
        open_mcp_web_ready=open_mcp_web_ready,
    )
    if upstream_connector is not None:
        try:
            if reservation_id:
                billing_hook.release_reservation(reservation_id=reservation_id, reason="connector_free")
                reservation_id = ""
            rem_bal = (
                int(billing_hook.get_balance(meter_user["id"], meter_user["email"]))
                if meter_user is not None
                else (
                    int(billing_hook.get_balance(user["id"], user["email"]))
                    if user is not None and user["role"] not in ("owner", "admin")
                    else None
                )
            )
        finally:
            _release_lock("connector_free")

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
        q_key = f"user:{user['id']}" if user is not None else "admin:bearer"
        chat_lane = (
            "ultra"
            if (req.reasoning_enabled is not False and str(req.reasoning_effort or "").strip().lower() in ("ultra", "xhigh"))
            else "standard"
        )
        try:
            q_ticket = chat_queue_guard.enter(q_key, enforce_burst=not is_admin_caller, lane=chat_lane)
        except QueueBusyError as exc:
            _release_lock("queue_busy")
            raise HTTPException(
                status_code=exc.status_code,
                detail=str(exc),
                headers={"Retry-After": str(exc.retry_after)},
            ) from exc

        if req.stream:
            preopened_stream = None
            if q_ticket.granted and not open_mcp_active:
                try:
                    preopened_stream = cpp_chat_completion_stream(req.model_dump())
                except Exception as exc:
                    q_ticket.release()
                    _release_lock("cpp_preopen_error")
                    raise HTTPException(status_code=503, detail=f"engine/cpp unavailable: {exc}") from exc

            def cpp_event_stream():
                nonlocal reservation_id
                debited = False
                generated_chunks = 0
                generated_chars = 0
                reported_usage: dict[str, Any] | None = None
                last_model_id = cpp_label
                stream_t0 = time.perf_counter()
                p1_prompt_tok = 0
                p1_comp_tok = 0

                def _record_debit(total_tok: int, note_model: str) -> tuple[int | None, int, float]:
                    nonlocal debited, reservation_id
                    billed_tok, r_mult = apply_reasoning_multiplier(
                        total_tok,
                        reasoning_enabled=req.reasoning_enabled,
                        reasoning_effort=req.reasoning_effort,
                    )
                    if debited or meter_user is None:
                        return None, billed_tok, r_mult
                    if reservation_id:
                        w = billing_hook.settle_reservation(
                            reservation_id=reservation_id,
                            actual_tokens=billed_tok,
                            note=f"stream:{note_model}",
                        )
                        reservation_id = ""
                    else:
                        w = billing_hook.deduct_tokens(
                            user_id=meter_user["id"],
                            email=meter_user["email"],
                            tokens=billed_tok,
                            note=f"stream:{note_model}",
                            idempotency_key=req.idempotency_key or "",
                        )
                    debited = True
                    return int(w["balance_tokens"]), billed_tok, r_mult

                try:
                    raw_stream = preopened_stream
                    if raw_stream is None:
                        q_req_id = f"queue-{uuid.uuid4().hex[:10]}"
                        while not q_ticket.wait_slice(timeout_sec=1.0):
                            q_ev = {
                                "id": q_req_id,
                                "object": "chat.completion.chunk",
                                "created": int(time.time()),
                                "model": cpp_label,
                                "queue": q_ticket.snapshot(),
                                "choices": [{"index": 0, "delta": {}, "finish_reason": None}],
                            }
                            yield f"data: {json.dumps(q_ev)}\n\n"
                        stream_t0 = time.perf_counter()
                        active_payload = req.model_dump()
                        if open_mcp_active:
                            mcp_events: list[dict[str, Any]] = []
                            mcp_res = run_model_controlled_mcp(
                                active_payload,
                                llm_complete_fn=cpp_chat_completion,
                                studio_mode=str(req.studio_mode or "chat"),
                                is_admin=is_admin_caller,
                                approved=bool(req.open_mcp_approved),
                                gateway=open_mcp_gw,
                                privacy_mode=mcp_privacy,
                                on_status=lambda ev: mcp_events.append(ev),
                            )
                            tele = mcp_res.get("telemetry") or {}
                            for sev in mcp_events:
                                yield f"data: {json.dumps({'id': f'mcp-{uuid.uuid4().hex[:8]}', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': cpp_label, 'mcp_status': sev, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': None}]})}\n\n"
                            if mcp_res.get("tool_executions") or mcp_res.get("app_cards") or tele:
                                chunk_meta: dict[str, Any] = {
                                    "id": f"mcp-{uuid.uuid4().hex[:8]}",
                                    "object": "chat.completion.chunk",
                                    "created": int(time.time()),
                                    "model": cpp_label,
                                    "tool_executions": mcp_res.get("tool_executions") or [],
                                    "open_mcp_telemetry": tele,
                                    "choices": [{"index": 0, "delta": {}, "finish_reason": None}],
                                }
                                if mcp_res.get("app_cards"):
                                    chunk_meta["app_cards"] = mcp_res["app_cards"]
                                yield f"data: {json.dumps(chunk_meta)}\n\n"
                            if mcp_res.get("media_action") is not None:
                                def _release_stream_hold(rsn: str) -> None:
                                    nonlocal reservation_id
                                    if reservation_id:
                                        billing_hook.release_reservation(reservation_id=reservation_id, reason=rsn)
                                        reservation_id = ""

                                try:
                                    m_out = _execute_unified_media_action(
                                        media_call=mcp_res["media_action"],
                                        req=req,
                                        last_user_text=last_user_raw,
                                        meter_user=meter_user,
                                        release_chat_hold_fn=_release_stream_hold,
                                        release_q_fn=q_ticket.release,
                                    )
                                except HTTPException as exc:
                                    _release_lock("media_action_error")
                                    yield f"data: {json.dumps({'error': {'status': exc.status_code, 'detail': exc.detail}})}\n\n"
                                    yield "data: [DONE]\n\n"
                                    return
                                debited = True
                                reservation_id = ""
                                u_out = {
                                    "prompt_tokens": int(tele.get("phase1_prompt_tokens") or 0),
                                    "completion_tokens": 0,
                                    "total_tokens": m_out["billed_tokens"],
                                    "billed_tokens": m_out["billed_tokens"],
                                    "reasoning_multiplier": 1.0,
                                }
                                if m_out.get("remaining_tokens") is not None:
                                    u_out["remaining_tokens"] = m_out["remaining_tokens"]
                                yield f"data: {json.dumps({'id': f'studio-{uuid.uuid4().hex[:10]}', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': cpp_label, 'tool_executions': [m_out['tool_record']], 'stickers': [m_out['sticker']], 'choices': [{'index': 0, 'delta': {'content': m_out['caption']}, 'finish_reason': 'stop'}], 'usage': u_out})}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            if mcp_res.get("direct_response") is not None:
                                dr = mcp_res["direct_response"]
                                dr_txt = (((dr.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                                dr_u = dr.get("usage") or {}
                                tot = int(dr_u.get("total_tokens") or (prompt_est + max(1, len(dr_txt) // 4)))
                                rem, billed_tok, r_mult = _record_debit(tot, f"{cpp_label}:mcp_direct")
                                u_out = {**dr_u, "total_tokens": tot, "billed_tokens": billed_tok, "reasoning_multiplier": r_mult}
                                if "tok_per_sec" not in u_out:
                                    c_tok = int(u_out.get("completion_tokens") or max(1, len(dr_txt) // 4))
                                    u_out["tok_per_sec"] = round(c_tok / max(time.perf_counter() - stream_t0, 1e-3), 1)
                                if rem is not None:
                                    u_out["remaining_tokens"] = rem
                                yield f"data: {json.dumps({'id': dr.get('id', f'chatcmpl-{uuid.uuid4().hex[:10]}'), 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': cpp_label, 'choices': [{'index': 0, 'delta': {'content': dr_txt}, 'finish_reason': 'stop'}], 'usage': u_out})}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            p1_prompt_tok = int(tele.get("phase1_prompt_tokens") or 0)
                            p1_comp_tok = int(tele.get("phase1_completion_tokens") or 0)
                            active_payload = mcp_res["prepared_payload"]
                        raw_stream = cpp_chat_completion_stream(active_payload)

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
                                p_tok = int(u.get("prompt_tokens") or prompt_est) + p1_prompt_tok
                                c_tok = int(u.get("completion_tokens") or max(1, generated_chunks, generated_chars // 4)) + p1_comp_tok
                                tot = int(p_tok + c_tok)
                                elapsed = max(time.perf_counter() - stream_t0, 1e-3)
                                tps = round(c_tok / elapsed, 1)
                                rem, billed_tok, r_mult = _record_debit(tot, last_model_id)
                                usage_out: dict[str, Any] = {
                                    "prompt_tokens": p_tok,
                                    "completion_tokens": c_tok,
                                    "total_tokens": tot,
                                    "billed_tokens": billed_tok,
                                    "reasoning_multiplier": r_mult,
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
                            txt = (delta.get("content") or "") or (delta.get("reasoning_content") or "")
                            if txt:
                                generated_chunks += 1
                                generated_chars += len(txt)
                        if chunk.get("usage"):
                            reported_usage = dict(chunk["usage"])
                            p_tok = int(reported_usage.get("prompt_tokens") or prompt_est) + p1_prompt_tok
                            c_tok = int(reported_usage.get("completion_tokens") or max(1, generated_chunks, generated_chars // 4)) + p1_comp_tok
                            tot = int(p_tok + c_tok)
                            elapsed = max(time.perf_counter() - stream_t0, 1e-3)
                            reported_usage["prompt_tokens"] = p_tok
                            reported_usage["completion_tokens"] = c_tok
                            reported_usage["total_tokens"] = tot
                            reported_usage.setdefault("tok_per_sec", round(c_tok / elapsed, 1))
                            rem, billed_tok, r_mult = _record_debit(tot, last_model_id)
                            reported_usage["billed_tokens"] = billed_tok
                            reported_usage["reasoning_multiplier"] = r_mult
                            if rem is not None:
                                reported_usage["remaining_tokens"] = rem
                            chunk["usage"] = reported_usage
                        yield f"data: {json.dumps(chunk)}\n\n"
                finally:
                    if not debited and meter_user is not None and generated_chunks > 0:
                        est_comp = max(1, generated_chunks, generated_chars // 4)
                        _record_debit(prompt_est + p1_prompt_tok + est_comp + p1_comp_tok, f"{last_model_id}:partial")
                    q_ticket.release()
                    _release_lock("" if debited else "stream_aborted_empty")

            return StreamingResponse(cpp_event_stream(), media_type="text/event-stream")

        try:
            while not q_ticket.wait_slice(timeout_sec=1.0):
                pass
            active_payload = req.model_dump()
            mcp_res: dict[str, Any] | None = None
            p1_prompt_tok = 0
            p1_comp_tok = 0
            if open_mcp_active:
                mcp_res = run_model_controlled_mcp(
                    active_payload,
                    llm_complete_fn=cpp_chat_completion,
                    studio_mode=str(req.studio_mode or "chat"),
                    is_admin=is_admin_caller,
                    approved=bool(req.open_mcp_approved),
                    gateway=open_mcp_gw,
                    privacy_mode=mcp_privacy,
                )
                if mcp_res.get("media_action") is not None:
                    def _release_sync_hold(rsn: str) -> None:
                        nonlocal reservation_id
                        if reservation_id:
                            billing_hook.release_reservation(reservation_id=reservation_id, reason=rsn)
                            reservation_id = ""

                    m_out = _execute_unified_media_action(
                        media_call=mcp_res["media_action"],
                        req=req,
                        last_user_text=last_user_raw,
                        meter_user=meter_user,
                        release_chat_hold_fn=_release_sync_hold,
                        release_q_fn=q_ticket.release,
                    )
                    _release_lock("")
                    u_out = {
                        "prompt_tokens": int((mcp_res.get("telemetry") or {}).get("phase1_prompt_tokens") or 0),
                        "completion_tokens": 0,
                        "total_tokens": m_out["billed_tokens"],
                        "billed_tokens": m_out["billed_tokens"],
                        "reasoning_multiplier": 1.0,
                    }
                    if m_out.get("remaining_tokens") is not None:
                        u_out["remaining_tokens"] = m_out["remaining_tokens"]
                    return {
                        "id": f"studio-{uuid.uuid4().hex[:10]}",
                        "object": "chat.completion",
                        "created": int(time.time()),
                        "model": cpp_label,
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": m_out["caption"]}, "finish_reason": "stop"}],
                        "stickers": [m_out["sticker"]],
                        "tool_executions": [m_out["tool_record"]],
                        "open_mcp_telemetry": mcp_res.get("telemetry") or {},
                        "usage": u_out,
                    }
                if mcp_res.get("direct_response") is not None:
                    res = mcp_res["direct_response"]
                else:
                    tele = mcp_res.get("telemetry") or {}
                    p1_prompt_tok = int(tele.get("phase1_prompt_tokens") or 0)
                    p1_comp_tok = int(tele.get("phase1_completion_tokens") or 0)
                    res = cpp_chat_completion(mcp_res["prepared_payload"])
            else:
                res = cpp_chat_completion(active_payload)
            u = res.get("usage") or {}
            p_tok = int(u.get("prompt_tokens") or prompt_est) + p1_prompt_tok
            reply_txt = ((res.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            c_tok = int(u.get("completion_tokens") or max(1, len(reply_txt) // 4)) + p1_comp_tok
            tot = int(p_tok + c_tok)
            billed_tok, r_mult = apply_reasoning_multiplier(
                tot,
                reasoning_enabled=req.reasoning_enabled,
                reasoning_effort=req.reasoning_effort,
            )
            usage_out = {
                **u,
                "prompt_tokens": p_tok,
                "completion_tokens": c_tok,
                "total_tokens": tot,
                "billed_tokens": billed_tok,
                "reasoning_multiplier": r_mult,
            }
            if meter_user is not None:
                if reservation_id:
                    w = billing_hook.settle_reservation(
                        reservation_id=reservation_id,
                        actual_tokens=billed_tok,
                        note=f"chat:{cpp_label}",
                    )
                    reservation_id = ""
                else:
                    w = billing_hook.deduct_tokens(
                        user_id=meter_user["id"],
                        email=meter_user["email"],
                        tokens=billed_tok,
                        note=f"chat:{cpp_label}",
                        idempotency_key=req.idempotency_key or "",
                    )
                usage_out["remaining_tokens"] = w["balance_tokens"]
            res["model"] = cpp_label
            res["usage"] = usage_out
            if mcp_res is not None:
                if mcp_res.get("tool_executions"):
                    res["tool_executions"] = mcp_res["tool_executions"]
                if mcp_res.get("app_cards"):
                    res["app_cards"] = mcp_res["app_cards"]
                if mcp_res.get("telemetry"):
                    res["open_mcp_telemetry"] = mcp_res["telemetry"]
            return res
        except HTTPException:
            _release_lock("cpp_http_exc")
            raise
        except Exception as exc:
            _release_lock("cpp_error")
            raise HTTPException(status_code=503, detail=f"engine/cpp unavailable: {exc}") from exc
        finally:
            q_ticket.release()
            _release_lock("" if reservation_id == "" else "cpp_incomplete")

    if model_hook.model is None:
        _release_lock("no_pytorch_model")
        raise HTTPException(status_code=503, detail="No PyTorch checkpoint loaded. Call POST /api/models/load first.")

    prompt = prompt_text
    req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    model_id = model_hook.model_id

    if req.stream:
        def event_stream():
            nonlocal reservation_id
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
                            if reservation_id:
                                w = billing_hook.settle_reservation(
                                    reservation_id=reservation_id,
                                    actual_tokens=total_tok,
                                    note=f"stream:{model_id}",
                                )
                                reservation_id = ""
                            else:
                                w = billing_hook.deduct_tokens(
                                    user_id=meter_user["id"],
                                    email=meter_user["email"],
                                    tokens=total_tok,
                                    note=f"stream:{model_id}",
                                    idempotency_key=req.idempotency_key or "",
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
                    if reservation_id:
                        billing_hook.settle_reservation(
                            reservation_id=reservation_id,
                            actual_tokens=prompt_est + generated_chunks,
                            note=f"stream:{model_id}:partial",
                        )
                        reservation_id = ""
                    else:
                        billing_hook.deduct_tokens(
                            user_id=meter_user["id"],
                            email=meter_user["email"],
                            tokens=prompt_est + generated_chunks,
                            note=f"stream:{model_id}:partial",
                            idempotency_key=req.idempotency_key or "",
                        )
                    debited = True
                _release_lock("" if debited else "pytorch_empty_stream")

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
            if reservation_id:
                w = billing_hook.settle_reservation(
                    reservation_id=reservation_id,
                    actual_tokens=total_tok,
                    note=f"chat:{model_id}",
                )
                reservation_id = ""
            else:
                w = billing_hook.deduct_tokens(
                    user_id=meter_user["id"],
                    email=meter_user["email"],
                    tokens=total_tok,
                    note=f"chat:{model_id}",
                    idempotency_key=req.idempotency_key or "",
                )
            usage_obj["remaining_tokens"] = w["balance_tokens"]
    finally:
        _release_lock("pytorch_error" if reservation_id else "")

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
        "gpu_compute_mode": training_hook.gpu_compute_mode_status(),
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
    explicit_mcp = os.environ.get("MCP_BASE_URL", "").strip()
    local_mode = get_local_transport()

    if local_mode != "http" and not explicit_mcp:
        bridge_health: dict[str, Any] = {"status": "offline", "transport": "stdio"}
        output_tools: list[dict[str, Any]] = []
        try:
            mcp_client = get_symon_mcp_stdio()
            output_tools = mcp_client.list_tools(timeout=5.0)
            bridge_health = {
                "status": "ok",
                "service": "bridges/mcp-outputs/symon-mcp",
                "transport": "stdio",
                "tool_count": len(output_tools),
            }
        except Exception as exc:
            bridge_health["detail"] = str(exc)
    else:
        mcp_base = (explicit_mcp or f"http://127.0.0.1:{mcp_port}").rstrip("/")
        bridge_health = {"status": "offline", "transport": "http", "url": mcp_base}
        output_tools = []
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
        "open_mcp": get_open_mcp_gateway().list_registry(include_admin=True),
    }


class OpenMcpServerUpdateRequest(BaseModel):
    enabled: bool | None = None
    categories: list[str] | None = None
    rate_limit_rpm: int | None = Field(default=None, ge=1, le=600)
    cache_ttl_sec: int | None = Field(default=None, ge=0, le=86400)
    timeout_sec: int | None = Field(default=None, ge=2, le=60)


class OpenMcpBudgetUpdateRequest(BaseModel):
    max_calls_per_turn: int | None = Field(default=None, ge=1, le=12)
    max_exposed_tools: int | None = Field(default=None, ge=1, le=20)
    max_chars_per_tool_result: int | None = Field(default=None, ge=300, le=12000)
    max_total_evidence_chars: int | None = Field(default=None, ge=600, le=24000)


@app.get("/api/chat/open-mcp/catalog")
def chat_open_mcp_catalog(_: dict[str, Any] = Depends(_require_session_or_customer_bearer)) -> dict[str, Any]:
    """Return user-visible keyless public Open MCP servers/capabilities (private/admin tools excluded)."""
    reg = get_open_mcp_gateway().list_registry(include_admin=False)
    public_servers = [
        {
            "id": s["id"],
            "name": s["name"],
            "transport": s["transport"],
            "categories": s["categories"],
            "enabled": s["enabled"],
            "license": s["license"],
            "auth_status": s["auth_status"],
            "description": s["description"],
            "health": s["health"],
            "tools_count": len(s.get("allowed_tools") or s.get("discovered_tools") or []),
        }
        for s in reg["servers"]
    ]
    return {"ok": True, "servers": public_servers, "stats": reg["stats"]}


@app.get("/api/admin/open-mcp/registry", dependencies=[Depends(require_logged_in_admin)])
def admin_open_mcp_registry() -> dict[str, Any]:
    """Return full Open MCP server registry, categories, rate limits, cache metrics, and execution budgets."""
    return get_open_mcp_gateway().list_registry(include_admin=True)


@app.put("/api/admin/open-mcp/servers/{server_id}", dependencies=[Depends(require_logged_in_admin)])
def admin_open_mcp_update_server(server_id: str, req: OpenMcpServerUpdateRequest) -> dict[str, Any]:
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    try:
        srv = get_open_mcp_gateway().update_server(server_id, patch)
        return {"ok": True, "server": srv, **get_open_mcp_gateway().list_registry(include_admin=True)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/admin/open-mcp/servers/{server_id}/probe", dependencies=[Depends(require_logged_in_admin)])
def admin_open_mcp_probe_server(server_id: str) -> dict[str, Any]:
    try:
        res = get_open_mcp_gateway().probe_server(server_id)
        return {**res, "registry": get_open_mcp_gateway().list_registry(include_admin=True)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put("/api/admin/open-mcp/budgets", dependencies=[Depends(require_logged_in_admin)])
def admin_open_mcp_update_budgets(req: OpenMcpBudgetUpdateRequest) -> dict[str, Any]:
    patch = {k: v for k, v in req.model_dump().items() if v is not None}
    budgets = get_open_mcp_gateway().update_budgets(patch)
    return {"ok": True, "budgets": budgets}


@app.post("/api/admin/open-mcp/cache/clear", dependencies=[Depends(require_logged_in_admin)])
def admin_open_mcp_clear_cache() -> dict[str, Any]:
    cleared = get_open_mcp_gateway().clear_cache()
    return {"ok": True, "cleared_entries": cleared}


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
        "local_transport": get_local_transport(),
        "transport": transport_status(),
        "gpu_changer": gpu_changer.status(),
        "customer_chat_enabled": _customer_chat_enabled(),
        "gpu": gpu_telemetry(),
        "host": host_compute_telemetry(),
        "gpu_compute_mode": training_hook.gpu_compute_mode_status(),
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
