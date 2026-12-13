"""Unified chat-to-media execution (cutout, stickers, SSD-1B images) and connector responses."""
from __future__ import annotations

import asyncio
import json
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from engine.api.hooks.billing_hook import InsufficientTokensError, image_token_cost
from engine.api.schemas import ChatCompletionRequest

from .chat_helpers import ChatBillingSession, extract_latest_attached_image_url

_UNIFIED_MEDIA_LOCK = threading.Lock()


def execute_unified_media_action(
    rt: Any,
    *,
    media_call: dict[str, Any],
    req: ChatCompletionRequest,
    last_user_text: str,
    billing: ChatBillingSession,
    release_q_fn: Any,
) -> dict[str, Any]:
    """Execute unified image generation, PNG sticker matte, or CPU cutout cleanly inside chat."""
    from engine.app.sigils import render as sigils_render
    from . import sigils as sigils_routes

    tool_name = str(media_call.get("tool_name") or "").strip()
    args = media_call.get("arguments") or {}

    if tool_name == "cutout_attached_sticker":
        img_url = extract_latest_attached_image_url(req.messages)
        if not img_url:
            raise HTTPException(status_code=400, detail="Attach a photo first to create a sticker cutout.")
        cost, note, kind = 25, "sigil:cutout", "sticker"
        alt_title = (last_user_text or "Sticker Cutout")[:72]
    elif tool_name == "render_png_sticker":
        if not sigils_render.weights_present():
            raise HTTPException(status_code=503, detail="Raster sticker engine weights are not installed.")
        subject = str(args.get("subject") or last_user_text or "clean emblem sticker").strip()
        key = "green" if str(args.get("key") or "").strip().lower() == "green" else "magenta"
        size, steps = 512, 10
        cost = image_token_cost(size=size, steps=steps)
        note, kind, alt_title = "sigil:render", "sticker", subject[:72]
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
        note, kind, alt_title = "image:symon-imager", "image", prompt_text[:72]
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported unified media tool: {tool_name}")

    release_q_fn()

    media_reservation_id = ""
    if billing.meter_user is not None:
        billing.release_hold_only("upgrade_to_media_hold")
        try:
            hold = rt.billing_hook.reserve_tokens(
                user_id=billing.meter_user["id"],
                email=billing.meter_user["email"],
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
            rt.billing_hook.release_reservation(reservation_id=media_reservation_id, reason="media_http_error")
        raise
    except Exception as exc:
        if media_reservation_id:
            rt.billing_hook.release_reservation(reservation_id=media_reservation_id, reason="media_exception")
        raise HTTPException(status_code=500, detail=f"Unified studio media failed: {exc}") from exc

    rem_bal = None
    if media_reservation_id:
        settled = rt.billing_hook.settle_reservation(
            reservation_id=media_reservation_id,
            actual_tokens=cost,
            note=note,
        )
        rem_bal = int(settled["balance_tokens"])

    billing.debited = True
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
        "billed_tokens": cost if billing.meter_user is not None else 0,
        "remaining_tokens": rem_bal,
    }


def handle_connector_response(
    rt: Any,
    *,
    req: ChatCompletionRequest,
    upstream_connector: dict[str, Any],
    user: dict[str, Any] | None,
    billing: ChatBillingSession,
    active_model_label: str,
) -> Any:
    """Return zero-token connector response over SSE or JSON while releasing pre-holds."""
    try:
        billing.release_hold_only("connector_free")
        rem_bal = (
            int(rt.billing_hook.get_balance(billing.meter_user["id"], billing.meter_user["email"]))
            if billing.meter_user is not None
            else (
                int(rt.billing_hook.get_balance(user["id"], user["email"]))
                if user is not None and user["role"] not in ("owner", "admin")
                else None
            )
        )
    finally:
        billing.release("connector_free")

    reply_text = str(upstream_connector["reply"])
    tool_execs = list(upstream_connector.get("tool_executions") or [])
    usage_out: dict[str, Any] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    if rem_bal is not None:
        usage_out["remaining_tokens"] = rem_bal
    conn_model_id = f"{active_model_label} · connector-check"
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
        "choices": [{"index": 0, "message": {"role": "assistant", "content": reply_text}, "finish_reason": "stop"}],
        "usage": usage_out,
        "tool_executions": tool_execs,
    }
