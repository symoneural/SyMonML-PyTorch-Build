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
import re
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

_API_DIR = str(Path(__file__).resolve().parent)
_STACK_ROOT = str(Path(__file__).resolve().parents[2])
for _p in (_STACK_ROOT, _API_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import Cookie, FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

import dependencies
from engine.app import apps_status, register_app_routers
from engine.app import ravencalc as _ravencalc_app
from hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME, SETTING_CUSTOMER_CHAT_ENABLED
from hooks.billing_hook import (
    BillingLedgerHook,
    InsufficientTokensError,
    apply_reasoning_multiplier,
    image_token_cost,
)
from hooks.chat_guard import format_symon_prompt
from hooks.connector_hook import ConnectorRegistry
from hooks.gpu_changer import GpuDiscChanger
from hooks.queue_guard import ChatQueueGuard, QueueBusyError
from hooks.cpp_hook import cpp_health, cpp_models
from hooks.cpp_openweight import cpp_chat_completion, cpp_chat_completion_stream, should_use_openweight_chat
from hooks.cpp_stdio_client import get_stdio_engine
from hooks.open_mcp_gateway import get_open_mcp_gateway, normalize_privacy_mode
from hooks.open_mcp_orchestrator import run_model_controlled_mcp
from hooks.dot_hook import DotHook
from hooks.feedback_hook import FeedbackInboxHook
from hooks.ide_hook import IdeBridgeHook
from hooks.mcp_stdio_client import get_symon_mcp_stdio
from hooks.minio_hook import list_artifacts, sync_action
from hooks.model_hook import ModelRuntimeHook
from hooks.teach_hook import TeachMemoryHook
from hooks.telemetry_hook import gpu_telemetry, host_compute_telemetry, read_advisories, scan_stack_ports
from hooks.training_hook import TrainingControlHook
from hooks.backup_hook import get_backup_manager
from inputs.registry import ApiInputRegistry
from outputs.registry import ApiOutputRegistry
from routes import (
    auth_and_access,
    billing_and_feedback,
    dot_and_ide,
    mcp_and_inputs,
    system_and_models,
    training_and_ops,
)
from schemas import ChatCompletionRequest, ChatMessage, ImageGenerateRequest


class _ApiRuntimeProxy:
    """Late-bound module namespace proxy preserving test monkeypatching on engine.api.app."""

    def __init__(self, module_name: str) -> None:
        self._module_name = module_name

    def __getattr__(self, name: str) -> Any:
        return getattr(sys.modules[self._module_name], name)


_RUNTIME = _ApiRuntimeProxy(__name__)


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
    return system_and_models.active_chat_meta(_RUNTIME)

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
    return dependencies.is_remote_host(request)


def _extract_session_user(request: Request, symon_session: str | None = Cookie(default=None)) -> dict[str, Any] | None:
    return dependencies.extract_session_user(_RUNTIME, request, symon_session)


def _caller_is_admin(
    request: Request,
    authorization: str | None = None,
    symon_session: str | None = None,
) -> bool:
    return dependencies.caller_is_admin(_RUNTIME, request, authorization, symon_session)


def _active_context_window(cpp_state: dict[str, Any] | None = None) -> int:
    return dependencies.active_context_window(cpp_state)


def _client_ip_from_request(request: Request) -> str:
    return dependencies.client_ip_from_request(request)


def _check_login_rate_limit(client_ip: str, email: str) -> None:
    dependencies.check_login_rate_limit(_RUNTIME, client_ip, email)


def _record_login_result(client_ip: str, email: str, *, success: bool) -> None:
    dependencies.record_login_result(_RUNTIME, client_ip, email, success=success)


def _check_signup_rate_limit(client_ip: str) -> None:
    dependencies.check_signup_rate_limit(_RUNTIME, client_ip)


_AUTH_DEPS = dependencies.make_auth_dependencies(_RUNTIME)
require_logged_in_user = _AUTH_DEPS["require_logged_in_user"]
require_logged_in_admin = _AUTH_DEPS["require_logged_in_admin"]
require_admin_auth = _AUTH_DEPS["require_admin_auth"]
_require_session_or_customer_bearer = _AUTH_DEPS["_require_session_or_customer_bearer"]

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

dependencies.register_security_middleware(app, _RUNTIME, ALLOWED_CORS_ORIGINS)
register_app_routers(app)
_ravencalc_app.set_request_guard(dependencies.make_ravencalc_guard(_RUNTIME))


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


def _resolve_chat_or_admin_caller(
    request: Request,
    authorization: str | None,
    symon_session: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    return dependencies.resolve_chat_or_admin_caller(_RUNTIME, request, authorization, symon_session)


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


_CUSTOMER_CHAT_OFF_MESSAGE = dependencies.CUSTOMER_CHAT_OFF_MESSAGE


def _customer_chat_enabled() -> bool:
    return system_and_models.customer_chat_enabled(_RUNTIME)


def _customer_chat_status_payload() -> dict[str, Any]:
    return system_and_models.customer_chat_status_payload(_RUNTIME)


def _infer_catalog_model_id(raw: str | None) -> str:
    return system_and_models.infer_catalog_model_id(_RUNTIME, raw)


def _has_servable_runtime(model_id: str) -> bool:
    return system_and_models.has_servable_runtime(model_id)


def _enforce_model_activation(requested: str | None, *, require_servable: bool = False) -> str:
    return system_and_models.enforce_model_activation(_RUNTIME, requested, require_servable=require_servable)


def _merged_models_with_activations() -> list[dict[str, Any]]:
    return system_and_models.merged_models_with_activations(_RUNTIME)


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


def _dot_infer(messages: list[dict[str, str]], max_tokens: int) -> dict[str, Any]:
    return dot_and_ide.dot_infer(_RUNTIME, messages, max_tokens)


app.include_router(auth_and_access.build_router(_RUNTIME))
app.include_router(billing_and_feedback.build_router(_RUNTIME))
app.include_router(dot_and_ide.build_router(_RUNTIME))
app.include_router(system_and_models.build_router(_RUNTIME))
app.include_router(mcp_and_inputs.build_router(_RUNTIME))
app.include_router(training_and_ops.build_router(_RUNTIME))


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
