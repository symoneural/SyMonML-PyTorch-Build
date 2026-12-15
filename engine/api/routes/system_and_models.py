"""System health, model catalog/loading, chat status, artifacts, teach memory, and connector routes."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from engine.api.dependencies import CUSTOMER_CHAT_OFF_MESSAGE
from engine.app.first_party_registry import list_first_party_apps
from engine.api.hooks.auth_hook import SETTING_CUSTOMER_CHAT_ENABLED
from engine.api.hooks.context_json import concise_system_context, load_context_bundle
from engine.api.hooks.transport_switch import get_local_transport
from engine.api.schemas import LoadModelRequest, SyncRequest, TeachRequest

_GEN_FILE_RE = re.compile(r"^gen-\d{13}-\d{1,10}\.png$")


def active_chat_meta(rt: Any) -> dict[str, str]:
    backend = rt.CHAT_DEFAULT_BACKEND if rt.CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
    if rt.CHAT_MODEL_LABEL:
        label = rt.CHAT_MODEL_LABEL
    elif backend == "cpp":
        models = (rt.cpp_models().get("data") or [])
        label = str(models[0].get("id")) if models and models[0].get("id") else "C++ GGUF Model"
    else:
        label = str(rt.model_hook.model_id or "Symon 27B")
    note = rt.CHAT_BUILD_NOTE or (
        f"{label} · Local C++ inference" if backend == "cpp" else f"{label} · Training build"
    )
    return {
        "backend": backend,
        "label": label,
        "active_backend": backend,
        "active_model_label": label,
        "build_note": note,
    }


def infer_catalog_model_id(rt: Any, raw: str | None) -> str:
    txt = str(raw or "").strip().lower()
    if not txt or txt in ("default", "symon", "symon-27b", "symon27b", "symon 27b", "qwen3.8-27b", "qwen38-27b", "cpp"):
        return "symon-27b"
    for m in rt.training_hook.discover_models():
        mid = str(m["id"]).lower()
        if txt == mid or mid in txt:
            return m["id"]
    return "symon-27b"


def has_servable_runtime(model_id: str) -> bool:
    if model_id == "symon-27b":
        return True
    stack_root = Path(os.environ.get("SYMON_TRAINING_ROOT", str(Path(__file__).resolve().parents[3] / "training")))
    exp_dir = stack_root / model_id / "exports"
    if exp_dir.is_dir() and any(exp_dir.rglob("*")):
        return True
    ckpt_dir = stack_root / model_id / "checkpoints"
    if ckpt_dir.is_dir() and any(ckpt_dir.rglob("*.pt")):
        return True
    return False


def merged_models_with_activations(rt: Any) -> list[dict[str, Any]]:
    """Return every Symon model enriched with persisted commissioning enable/disable status."""
    activations = rt.auth_hook.get_model_activations()
    os_active = {p.get("model_id") for p in rt.training_hook.discover_live_os_trainers()}
    out: list[dict[str, Any]] = []
    for m in rt.training_hook.discover_models():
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


def enforce_model_activation(rt: Any, requested: str | None, *, require_servable: bool = False) -> str:
    merged = {m["id"]: m for m in merged_models_with_activations(rt)}
    target_mid = infer_catalog_model_id(rt, requested)
    info = merged.get(target_mid)
    if info is not None and not bool(info.get("enabled")):
        raise HTTPException(
            status_code=403,
            detail=f"Model '{target_mid}' is disabled in Administration -> Models.",
        )
    if require_servable and info is not None and not has_servable_runtime(target_mid):
        raise HTTPException(
            status_code=503,
            detail=(
                f"Model '{target_mid}' is enabled in Administration, but has no exported/loaded serving weights yet. "
                f"Complete docs/{target_mid}.md commissioning before routing inference to it."
            ),
        )
    return target_mid


def customer_chat_enabled(rt: Any) -> bool:
    """Return the current customer-chat on/off setting (defaults to ON if unset)."""
    return rt.auth_hook.get_bool_setting(SETTING_CUSTOMER_CHAT_ENABLED, default=True)


def customer_chat_status_payload(rt: Any) -> dict[str, Any]:
    """Shared live status body for /api/chat/status, /api/auth/status, and /api/admin/settings."""
    enabled = rt._customer_chat_enabled()
    meta = rt._active_chat_meta()
    backend = meta["active_backend"]
    cpp_state = rt.cpp_health() if backend == "cpp" else {}
    backend_ready = bool(cpp_state.get("up")) if backend == "cpp" else (rt.model_hook.model is not None)
    context_window = rt._active_context_window(cpp_state)

    merged = merged_models_with_activations(rt)
    merged_by_id = {m["id"]: m for m in merged}
    activations = rt.auth_hook.get_model_activations()
    active_mid = infer_catalog_model_id(rt, meta["active_model_label"])
    active_info = merged_by_id.get(active_mid)
    if active_info is not None:
        active_model_enabled = bool(active_info.get("enabled"))
    elif active_mid in activations:
        active_model_enabled = bool(activations[active_mid].get("enabled"))
    else:
        active_model_enabled = True
    active_model_servable = has_servable_runtime(active_mid)
    commissioned_servable = [
        m["id"] for m in merged if m.get("enabled") and has_servable_runtime(m["id"])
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
        "message": None if enabled else CUSTOMER_CHAT_OFF_MESSAGE,
        "switch_scope": "Rejects new customer-facing chat generation before inference, tool "
        "dispatch, or token debit; an already accepted stream finishes normally.",
        "active_backend": backend,
        "backend_ready": backend_ready,
        "context_window": context_window,
        "active_model_id": active_mid,
        "active_model_label": meta["active_model_label"],
        "active_model_enabled": active_model_enabled,
        "active_model_servable": active_model_servable,
        "enabled_models": commissioned_servable,
        "enabled_models_count": len(commissioned_servable),
        "customer_chat_available": bool(enabled and backend_ready and active_model_enabled and active_model_servable),
        "admin_chat_available": bool(backend_ready and (len(commissioned_servable) > 0 if merged else active_model_enabled)),
        "unavailable_reason": unavailable_reason,
    }


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/api/public/gpu-status")
    def public_gpu_status() -> JSONResponse:
        """Live, display-safe GPU readout (VRAM, temp, load, power, clocks) shown in the chat sidebar."""
        return JSONResponse(rt.public_gpu_snapshot(), headers={"Cache-Control": "no-store"})

    @router.get("/api/apps/integrations")
    def api_first_party_integrations() -> dict[str, Any]:
        """List native SyMoNeuRaL application capabilities integrated with SymonChat."""
        return {"ok": True, "apps": list_first_party_apps()}

    @router.get("/api/gen/{filename}")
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

    @router.get("/health")
    def health(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        include_internal = rt._caller_is_admin(request, authorization, symon_session)
        backend = rt.CHAT_DEFAULT_BACKEND if rt.CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
        cpp_state = rt.cpp_health()
        ctx_window = rt._active_context_window(cpp_state)
        pytorch_status = dict(rt.model_hook.status())
        pytorch_loaded = bool(pytorch_status.get("loaded"))
        cpp_ready = (backend == "cpp") and bool(cpp_state.get("up"))
        inference_ready = pytorch_loaded or cpp_ready

        if pytorch_loaded:
            model_info: dict[str, Any] = {**pytorch_status, "context_window": ctx_window}
            if not include_internal:
                model_info.pop("checkpoint", None)
        elif cpp_ready:
            meta = rt._active_chat_meta()
            model_info = {
                "loaded": True,
                "model_id": meta["active_model_label"],
                "catalog_id": infer_catalog_model_id(rt, meta["active_model_label"]),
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
            payload["port"] = rt.APP_PORT
            payload["local_transport"] = get_local_transport()
            payload["memory_count"] = rt.teach_hook.count()
            payload["cpp"] = {**cpp_state, "context_window": ctx_window}
        return payload

    @router.get("/api/context/profile")
    def public_context_profile(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Return verified SyMoNeuRaL JSON identity, hardware, custom skills, and Sigils taxonomy."""
        bundle = load_context_bundle()
        is_admin = rt._caller_is_admin(request, authorization, symon_session)
        if not is_admin:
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

    @router.get("/v1/models")
    def list_models(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        is_admin = rt._caller_is_admin(request, authorization, symon_session)
        backend = rt.CHAT_DEFAULT_BACKEND if rt.CHAT_DEFAULT_BACKEND in ("pytorch", "cpp") else "pytorch"
        cpp_state = rt.cpp_health() if backend == "cpp" else {}
        ctx_window = rt._active_context_window(cpp_state)
        merged = merged_models_with_activations(rt)
        enabled_map = {m["id"]: bool(m.get("enabled", False)) for m in merged}
        local_ckpts = [
            c
            for c in rt.model_hook.discover_local_checkpoints()
            if enabled_map.get(infer_catalog_model_id(rt, c.get("rel_path") or c.get("id")), True)
        ]
        merged_by_id = {m["id"]: m for m in merged}
        data = []
        for c in local_ckpts:
            inferred_mid = infer_catalog_model_id(rt, c.get("rel_path") or c.get("id"))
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
        meta = rt._active_chat_meta()
        active_mid = infer_catalog_model_id(rt, meta["active_model_label"])
        active_enabled = bool(merged_by_id.get(active_mid, {}).get("enabled", True))
        if not data and backend == "cpp" and bool(cpp_state.get("up")) and active_enabled:
            data.append(
                {
                    "id": active_mid,
                    "name": meta["active_model_label"],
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
                "servable": has_servable_runtime(m["id"]),
            }
            for m in merged
            if m.get("enabled")
        ]
        if rt.model_hook.model is not None:
            reported_active_model = rt.model_hook.model_id
        elif backend == "cpp" and bool(cpp_state.get("up")) and active_enabled:
            reported_active_model = active_mid
        else:
            reported_active_model = rt.model_hook.model_id
        return {
            "object": "list",
            "active_model": reported_active_model,
            "data": data,
            "commissioned_models": commissioned,
            "enabled_models": [m["id"] for m in commissioned],
            "disabled_models": [m["id"] for m in merged if not m.get("enabled")],
        }

    @router.get("/api/chat/status")
    def public_chat_status() -> dict[str, Any]:
        """Public endpoint used by the chat UI to decide whether to disable the composer."""
        return {"ok": True, **rt._customer_chat_status_payload()}

    @router.get("/api/gpu/changer")
    def get_gpu_changer(_: dict[str, Any] = Depends(rt.require_logged_in_admin)) -> dict[str, Any]:
        return {"ok": True, **rt.gpu_changer.status()}

    @router.get("/api/chat/queue")
    def public_chat_queue_status() -> dict[str, Any]:
        """Public read-only snapshot of active GPU chat lanes and waiting lounge depth."""
        return {"ok": True, **rt.chat_queue_guard.status()}

    @router.post("/api/models/load", dependencies=[Depends(rt.require_admin_auth)])
    def load_model(req: LoadModelRequest) -> dict[str, Any]:
        rt._enforce_model_activation(req.checkpoint, require_servable=False)
        try:
            status = rt.model_hook.load_checkpoint(req.checkpoint)
            return {"ok": True, "model": status}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/models/unload", dependencies=[Depends(rt.require_admin_auth)])
    def unload_model() -> dict[str, Any]:
        return {"ok": True, "model": rt.model_hook.unload_checkpoint()}

    @router.post("/api/teach", dependencies=[Depends(rt.require_admin_auth)])
    def teach_correction(req: TeachRequest) -> dict[str, Any]:
        loss_before: float | None = None
        loss_after: float | None = None
        update_info: dict[str, Any] | None = None

        if req.apply_update:
            if rt.model_hook.model is None:
                raise HTTPException(status_code=503, detail="Cannot apply live update: no checkpoint loaded.")
            try:
                update_info = rt.model_hook.live_micro_update(
                    req.prompt, req.desired_response, lr=req.lr, steps=req.steps
                )
                loss_before = update_info["loss_before"]
                loss_after = update_info["loss_after"]
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        saved = rt.teach_hook.record_interaction(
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

    @router.get("/api/memory", dependencies=[Depends(rt.require_admin_auth)])
    def get_memory(q: str = Query(default=""), limit: int = Query(default=25, ge=1, le=200)) -> dict[str, Any]:
        rows = rt.teach_hook.search(query=q, limit=limit)
        return {"query": q, "count": len(rows), "total": rt.teach_hook.count(), "items": rows}

    @router.get("/api/artifacts", dependencies=[Depends(rt.require_admin_auth)])
    def get_artifacts() -> dict[str, Any]:
        return {
            "minio": rt.list_artifacts(),
            "local_checkpoints": rt.model_hook.discover_local_checkpoints(),
        }

    @router.post("/api/artifacts/sync", dependencies=[Depends(rt.require_admin_auth)])
    def post_artifacts_sync(req: SyncRequest) -> dict[str, Any]:
        try:
            return rt.sync_action(req.action)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/api/chat/connectors")
    def chat_connectors_status(
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ):
        """Return truthful server-side, session-scoped connector status (read-only)."""
        user = rt._extract_session_user(request, symon_session)
        bearer_admin = False
        if user is None and authorization and authorization.startswith("Bearer "):
            provided = authorization.removeprefix("Bearer ").strip()
            if (rt.ADMIN_TOKEN and provided == rt.ADMIN_TOKEN) or (
                rt.auth_hook.verify_api_token(provided, required_scope="symontraining") is not None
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
            "connectors": rt.connector_hook.list_session_connectors(user=user, authenticated=True),
            "note": (
                "Server-verified session tool state. Browser-saved Tools picker entries "
                "or tools configured in another assistant are not connected to SymonChat."
            ),
        }

    return router
