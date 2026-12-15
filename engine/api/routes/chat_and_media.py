"""Chat completions (`/v1/chat/completions`) and raster image generation endpoints."""
from __future__ import annotations

import os
import re
import secrets
import time
from typing import Any

from fastapi import APIRouter, Cookie, Header, HTTPException, Request

from engine.api.dependencies import CUSTOMER_CHAT_OFF_MESSAGE
from engine.api.hooks.billing_hook import InsufficientTokensError, image_token_cost
from engine.api.hooks.open_mcp_gateway import normalize_privacy_mode
from engine.app.first_party_registry import ravencalc_intent
from engine.api.schemas import ChatCompletionRequest, ImageGenerateRequest

from .chat_backends import handle_cpp_backend, handle_pytorch_backend
from .chat_helpers import (
    ChatBillingSession,
    authenticate_chat_caller,
    content_to_text,
    extract_last_user_text,
    format_messages,
)
from .chat_media_bridge import handle_connector_response

_ChatBillingSession = ChatBillingSession

__all__ = [
    "ChatBillingSession",
    "_ChatBillingSession",
    "build_router",
    "content_to_text",
    "format_messages",
]


def build_router(rt: Any) -> APIRouter:
    router = APIRouter()

    @router.post("/api/images/generate")
    async def generate_raster_image(
        req: ImageGenerateRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        """Generate raster imagery on CUDA (SSD-1B Apache-2.0) via GpuDiscChanger with atomic token reservation."""
        from engine.app.sigils import render as sigils_render

        user, is_admin = rt._resolve_chat_or_admin_caller(request, authorization, symon_session)
        if user is None and not is_admin:
            raise HTTPException(status_code=401, detail="Please sign in at /symonchat/ to generate images.")

        if not is_admin and not rt._customer_chat_enabled():
            raise HTTPException(status_code=503, detail=CUSTOMER_CHAT_OFF_MESSAGE)
        if not sigils_render.weights_present():
            raise HTTPException(status_code=503, detail="Raster image engine weights are not installed.")

        image_cost = image_token_cost(size=req.size, steps=req.steps)
        reservation_id = ""
        if user is not None and not is_admin:
            try:
                hold = rt.billing_hook.reserve_tokens(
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
                rt.billing_hook.release_reservation(reservation_id=reservation_id, reason="gpu_busy")
            raise HTTPException(status_code=503, detail=f"GPU busy: {exc}") from None
        except Exception:
            if reservation_id:
                rt.billing_hook.release_reservation(reservation_id=reservation_id, reason="render_failed")
            raise

        rem_bal = None
        if reservation_id:
            settled = rt.billing_hook.settle_reservation(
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
            "changer": rt.gpu_changer.status(),
            "tokens_charged": image_cost if reservation_id else 0,
            "remaining_tokens": rem_bal,
        }

    def _user_added_providers(rt_: Any, user_: dict[str, Any] | None) -> frozenset[str]:
        svc = getattr(rt_, "get_custom_mcp_service", None)
        if not user_ or not user_.get("id") or svc is None:
            return frozenset()
        try:
            service = svc()
            return service.added_official_providers(int(user_["id"])) if service is not None else frozenset()
        except Exception:
            return frozenset()

    @router.post("/v1/chat/completions")
    def chat_completions(
        req: ChatCompletionRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ):
        user, is_admin_caller = authenticate_chat_caller(rt, request, authorization, symon_session)
        last_user_raw = extract_last_user_text(req.messages)
        is_free_suggest_turn = bool(re.match(r"^\s*/suggest(?:\s+|$)", last_user_raw, re.IGNORECASE))

        billing = ChatBillingSession(
            rt,
            user=user,
            is_free_turn=is_free_suggest_turn,
            max_tokens=req.max_tokens,
            idempotency_key=req.idempotency_key or "",
        )
        backend = (req.backend or rt.CHAT_DEFAULT_BACKEND or "pytorch").strip().lower()
        prompt_text = format_messages(req.messages)
        prompt_est = max(1, len(prompt_text) // 4)
        meta = rt._active_chat_meta()

        try:
            rt._enforce_model_activation(req.model, require_servable=True)
        except HTTPException:
            billing.release("model_disabled")
            raise

        open_mcp_gw = rt.get_open_mcp_gateway()
        mcp_privacy = normalize_privacy_mode(req.mcp_privacy_mode or os.environ.get("SYMON_MCP_PRIVACY_DEFAULT", "standard"))
        # Under "offline" the tool pass runs only when the user explicitly asks for the calculator: a request,
        # not an inference. Public, custom and connector tools all return nothing in that mode.
        calculator_requested = ravencalc_intent(last_user_raw) == "requested"
        open_mcp_active = (
            backend == "cpp"
            and (mcp_privacy != "offline" or calculator_requested)
            and req.use_open_mcp is not False
            and os.environ.get("SYMON_OPEN_MCP_ENABLED", "1") != "0"
            and (req.use_open_mcp is True or rt.should_use_openweight_chat(requested_model=req.model))
        )
        open_mcp_web_ready = bool(
            open_mcp_active
            and mcp_privacy != "offline"
            and any(
                s.get("enabled") and s.get("visibility", "public") == "public"
                for s in open_mcp_gw.list_registry(include_admin=False)["servers"]
            )
        )

        upstream_connector = rt.connector_hook.maybe_handle_chat_connector_request(
            [m.model_dump() for m in req.messages],
            user=user,
            authenticated=True,
            open_mcp_web_ready=open_mcp_web_ready,
            user_added_providers=_user_added_providers(rt, user),
        )
        if upstream_connector is not None:
            return handle_connector_response(
                rt,
                req=req,
                upstream_connector=upstream_connector,
                user=user,
                billing=billing,
                active_model_label=meta["active_model_label"],
            )

        if backend == "cpp":
            return handle_cpp_backend(
                rt,
                req=req,
                user=user,
                is_admin_caller=is_admin_caller,
                billing=billing,
                cpp_label=meta["active_model_label"],
                prompt_est=prompt_est,
                last_user_raw=last_user_raw,
                open_mcp_active=open_mcp_active,
                open_mcp_gw=open_mcp_gw,
                mcp_privacy=mcp_privacy,
            )

        return handle_pytorch_backend(
            rt,
            req=req,
            billing=billing,
            prompt_text=prompt_text,
            prompt_est=prompt_est,
        )

    return router
