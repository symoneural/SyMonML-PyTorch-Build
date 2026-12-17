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

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

_STACK_ROOT = str(Path(__file__).resolve().parents[2])
if _STACK_ROOT not in sys.path:
    sys.path.insert(0, _STACK_ROOT)

from fastapi import Cookie, FastAPI, Request

from engine.api import dependencies
from engine.app import apps_status
from engine.api.hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME
from engine.api.hooks.billing_hook import BillingLedgerHook
from engine.api.hooks.connector_hook import ConnectorRegistry
from engine.api.hooks.gpu_changer import GpuDiscChanger
from engine.api.hooks.queue_guard import ChatQueueGuard
from engine.api.hooks.cpp_hook import cpp_health, cpp_models
from engine.api.hooks.cpp_openweight import cpp_chat_completion, cpp_chat_completion_stream, should_use_openweight_chat
from engine.api.hooks.cpp_stdio_client import get_stdio_engine
from engine.api.hooks.custom_mcp_service import get_custom_mcp_service
from engine.api.hooks.open_mcp_gateway import get_open_mcp_gateway
from engine.api.hooks.open_mcp_orchestrator import run_model_controlled_mcp
from engine.api.hooks.dot_hook import DotHook
from engine.api.hooks.feedback_hook import FeedbackInboxHook
from engine.api.hooks.ide_hook import IdeBridgeHook
from engine.api.hooks.mcp_stdio_client import get_symon_mcp_stdio
from engine.api.hooks.minio_hook import list_artifacts, sync_action
from engine.api.hooks.model_hook import ModelRuntimeHook
from engine.api.hooks.swarms_runner import SwarmsAgentRunner, SwarmsService
from engine.api.hooks.swarms_store import SwarmsRunStore
from engine.api.hooks.teach_hook import TeachMemoryHook
from engine.api.hooks.telemetry_hook import (
    gpu_telemetry,
    host_compute_telemetry,
    public_gpu_snapshot,
    read_advisories,
    scan_stack_ports,
)
from engine.api.hooks.training_hook import TrainingControlHook
from engine.api.hooks.backup_hook import get_backup_manager
from engine.api.inputs.registry import ApiInputRegistry
from engine.api.outputs.registry import ApiOutputRegistry
from engine.api.routes.app_gateway import build_router as build_app_gateway_router
from engine.api.routes import (
    app_portal,
    apps,
    auth_and_access,
    billing_and_feedback,
    chat_and_media,
    chat_share,
    custom_mcp,
    dot_and_ide,
    mcp_and_inputs,
    oauth,
    passkeys,
    swarms,
    system_and_models,
    training_and_ops,
)
from engine.api.schemas import ChatCompletionRequest, ChatMessage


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
swarms_store = SwarmsRunStore()
swarms_runner = SwarmsAgentRunner()
swarms_service = SwarmsService(store=swarms_store, runner=swarms_runner)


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
                    model_hook.unload_checkpoint()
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


def _check_password_reset_rate_limit(client_ip: str, email: str) -> None:
    dependencies.check_password_reset_rate_limit(_RUNTIME, client_ip, email)


def _check_magic_link_rate_limit(client_ip: str, email: str) -> None:
    dependencies.check_magic_link_rate_limit(_RUNTIME, client_ip, email)


_AUTH_DEPS = dependencies.make_auth_dependencies(_RUNTIME)
require_logged_in_user = _AUTH_DEPS["require_logged_in_user"]
require_logged_in_admin = _AUTH_DEPS["require_logged_in_admin"]
require_admin_auth = _AUTH_DEPS["require_admin_auth"]
_require_session_or_customer_bearer = _AUTH_DEPS["_require_session_or_customer_bearer"]

app = FastAPI(
    title="SyMoNeuRaL Engine API",
    version="1.0.0",
    description="Headless local neural compute, live teaching, MinIO artifacts & sysadmin telemetry.",
)

_DEFAULT_CORS = "https://symoneural.com,https://www.symoneural.com,http://127.0.0.1:8000,http://localhost:8000"
ALLOWED_CORS_ORIGINS: list[str] = [
    o.strip()
    for o in os.environ.get("SYMON_CORS_ORIGINS", _DEFAULT_CORS).split(",")
    if o.strip()
]

dependencies.register_security_middleware(app, _RUNTIME, ALLOWED_CORS_ORIGINS)


def _resolve_chat_or_admin_caller(
    request: Request,
    authorization: str | None,
    symon_session: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    return dependencies.resolve_chat_or_admin_caller(_RUNTIME, request, authorization, symon_session)


_CUSTOMER_CHAT_OFF_MESSAGE = dependencies.CUSTOMER_CHAT_OFF_MESSAGE
_content_to_text = chat_and_media.content_to_text
_format_messages = chat_and_media.format_messages


def _customer_chat_enabled() -> bool:
    return system_and_models.customer_chat_enabled(_RUNTIME)


def _customer_chat_status_payload() -> dict[str, Any]:
    return system_and_models.customer_chat_status_payload(_RUNTIME)


def _enforce_model_activation(requested: str | None, *, require_servable: bool = False) -> str:
    return system_and_models.enforce_model_activation(_RUNTIME, requested, require_servable=require_servable)


def _merged_models_with_activations() -> list[dict[str, Any]]:
    return system_and_models.merged_models_with_activations(_RUNTIME)


def _dot_infer(messages: list[dict[str, str]], max_tokens: int) -> dict[str, Any]:
    return dot_and_ide.dot_infer(_RUNTIME, messages, max_tokens)


app.include_router(apps.build_router(_RUNTIME))
app.include_router(auth_and_access.build_router(_RUNTIME))
app.include_router(oauth.build_router(_RUNTIME))
app.include_router(passkeys.build_router(_RUNTIME))
app.include_router(app_portal.build_router(_RUNTIME))
app.include_router(build_app_gateway_router(_RUNTIME))
app.include_router(billing_and_feedback.build_router(_RUNTIME))
app.include_router(dot_and_ide.build_router(_RUNTIME))
app.include_router(system_and_models.build_router(_RUNTIME))
app.include_router(mcp_and_inputs.build_router(_RUNTIME))
app.include_router(custom_mcp.build_router(_RUNTIME))
app.include_router(chat_share.build_router(_RUNTIME))
app.include_router(training_and_ops.build_router(_RUNTIME))
app.include_router(chat_and_media.build_router(_RUNTIME))
app.include_router(swarms.build_router(_RUNTIME))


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
