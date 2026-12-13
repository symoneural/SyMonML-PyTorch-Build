"""Chat completions (`/v1/chat/completions`), raster image generation, and unified media execution."""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Cookie, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from dependencies import CUSTOMER_CHAT_OFF_MESSAGE
from hooks.billing_hook import (
    InsufficientTokensError,
    apply_reasoning_multiplier,
    image_token_cost,
)
from hooks.chat_guard import format_symon_prompt
from hooks.open_mcp_gateway import normalize_privacy_mode
from hooks.queue_guard import QueueBusyError
from schemas import ChatCompletionRequest, ChatMessage, ImageGenerateRequest

_UNIFIED_MEDIA_LOCK = threading.Lock()


def content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(p for p in parts if p)
    return str(content or "")


def format_messages(messages: list[ChatMessage]) -> str:
    return format_symon_prompt([{"role": m.role, "content": content_to_text(m.content)} for m in messages])


def _extract_last_user_text(messages: list[ChatMessage]) -> str:
    for msg in reversed(messages):
        if str(msg.role or "").strip().lower() != "user":
            continue
        if isinstance(msg.content, list):
            return " ".join(
                str(it.get("text") or "") for it in msg.content if isinstance(it, dict) and it.get("type") == "text"
            ).strip()
        return str(msg.content or "").strip()
    return ""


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


class _ChatBillingSession:
    """Manages per-user lock, token hold, atomic settlement/deduction, and clean release."""

    def __init__(
        self,
        rt: Any,
        *,
        user: dict[str, Any] | None,
        is_free_turn: bool,
        max_tokens: int | None,
        idempotency_key: str,
    ) -> None:
        self.rt = rt
        self.meter_user: dict[str, Any] | None = None
        self.user_lock: threading.Lock | None = None
        self.reservation_id = ""
        self.idempotency_key = idempotency_key or ""
        self.debited = False

        if not is_free_turn and user is not None and user["role"] not in ("owner", "admin"):
            lock = rt._get_user_chat_lock(int(user["id"]))
            lock.acquire()
            self.user_lock = lock
            try:
                hold_budget = max(1, min(int(max_tokens or 128), 256))
                hold_res = rt.billing_hook.reserve_tokens(
                    user_id=user["id"],
                    email=user["email"],
                    tokens=hold_budget,
                    kind="chat_usage",
                    note="chat:hold",
                    idempotency_key=self.idempotency_key,
                    allow_partial=True,
                )
                if hold_res.get("duplicate"):
                    raise HTTPException(
                        status_code=409,
                        detail="Duplicate chat completion request blocked by idempotency_key.",
                    )
                self.reservation_id = str(hold_res["reservation_id"])
                self.meter_user = user
            except InsufficientTokensError:
                lock.release()
                self.user_lock = None
                raise HTTPException(
                    status_code=402,
                    detail="Insufficient SymonChat tokens (balance: 0). Purchase a token pack to continue.",
                ) from None
            except Exception:
                lock.release()
                self.user_lock = None
                raise

    def release_hold_only(self, reason: str) -> None:
        if reason and self.reservation_id:
            try:
                self.rt.billing_hook.release_reservation(reservation_id=self.reservation_id, reason=reason)
            except Exception:
                pass
            self.reservation_id = ""

    def release(self, release_hold_reason: str = "") -> None:
        self.release_hold_only(release_hold_reason)
        if self.user_lock is not None and self.user_lock.locked():
            self.user_lock.release()

    def settle(self, tokens: int, *, note: str) -> int | None:
        if self.debited or self.meter_user is None:
            return None
        if self.reservation_id:
            w = self.rt.billing_hook.settle_reservation(
                reservation_id=self.reservation_id,
                actual_tokens=tokens,
                note=note,
            )
            self.reservation_id = ""
        else:
            w = self.rt.billing_hook.deduct_tokens(
                user_id=self.meter_user["id"],
                email=self.meter_user["email"],
                tokens=tokens,
                note=note,
                idempotency_key=self.idempotency_key,
            )
        self.debited = True
        return int(w["balance_tokens"])


def _execute_unified_media_action(
    rt: Any,
    *,
    media_call: dict[str, Any],
    req: ChatCompletionRequest,
    last_user_text: str,
    billing: _ChatBillingSession,
    release_q_fn: Any,
) -> dict[str, Any]:
    """Execute unified image generation, PNG sticker matte, or CPU cutout cleanly inside chat."""
    from engine.app.sigils import render as sigils_render
    from engine.app.sigils import routes as sigils_routes

    tool_name = str(media_call.get("tool_name") or "").strip()
    args = media_call.get("arguments") or {}

    if tool_name == "cutout_attached_sticker":
        img_url = _extract_latest_attached_image_url(req.messages)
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


def _authenticate_chat_caller(
    rt: Any,
    request: Request,
    authorization: str | None,
    symon_session: str | None,
) -> tuple[dict[str, Any] | None, bool]:
    user = rt._extract_session_user(request, symon_session)
    bearer_admin = False
    if user is None and authorization and authorization.startswith("Bearer "):
        provided = authorization.removeprefix("Bearer ").strip()
        if (rt.ADMIN_TOKEN and provided == rt.ADMIN_TOKEN) or (
            rt.auth_hook.verify_api_token(provided, required_scope="symontraining") is not None
        ):
            bearer_admin = True
        else:
            cust_tok = rt.auth_hook.verify_customer_api_token(provided)
            if cust_tok is not None:
                user = rt.auth_hook.get_user_by_id(int(cust_tok["user_id"]))
            if user is None:
                raise HTTPException(status_code=401, detail="Invalid or revoked Bearer token.")

    if user is None and not bearer_admin:
        raise HTTPException(status_code=401, detail="Please sign in at /symonchat/ to chat with Symon.")

    is_admin_caller = bearer_admin or (user is not None and user["role"] in ("owner", "admin"))
    if not is_admin_caller and not rt._customer_chat_enabled():
        raise HTTPException(status_code=503, detail=CUSTOMER_CHAT_OFF_MESSAGE)
    return user, is_admin_caller


def _handle_connector_response(
    rt: Any,
    *,
    req: ChatCompletionRequest,
    upstream_connector: dict[str, Any],
    user: dict[str, Any] | None,
    billing: _ChatBillingSession,
    active_model_label: str,
) -> Any:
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


def _studio_usage_from_media(m_out: dict[str, Any], phase1_prompt_tokens: int) -> dict[str, Any]:
    u_out = {
        "prompt_tokens": phase1_prompt_tokens,
        "completion_tokens": 0,
        "total_tokens": m_out["billed_tokens"],
        "billed_tokens": m_out["billed_tokens"],
        "reasoning_multiplier": 1.0,
    }
    if m_out.get("remaining_tokens") is not None:
        u_out["remaining_tokens"] = m_out["remaining_tokens"]
    return u_out


def _handle_cpp_backend(
    rt: Any,
    *,
    req: ChatCompletionRequest,
    user: dict[str, Any] | None,
    is_admin_caller: bool,
    billing: _ChatBillingSession,
    cpp_label: str,
    prompt_est: int,
    last_user_raw: str,
    open_mcp_active: bool,
    open_mcp_gw: Any,
    mcp_privacy: str,
) -> Any:
    q_key = f"user:{user['id']}" if user is not None else "admin:bearer"
    chat_lane = (
        "ultra"
        if (req.reasoning_enabled is not False and str(req.reasoning_effort or "").strip().lower() in ("ultra", "xhigh"))
        else "standard"
    )
    try:
        q_ticket = rt.chat_queue_guard.enter(q_key, enforce_burst=not is_admin_caller, lane=chat_lane)
    except QueueBusyError as exc:
        billing.release("queue_busy")
        raise HTTPException(status_code=exc.status_code, detail=str(exc), headers={"Retry-After": str(exc.retry_after)}) from exc

    def _debit_cpp(total_tok: int, note_model: str) -> tuple[int | None, int, float]:
        billed_tok, r_mult = apply_reasoning_multiplier(
            total_tok,
            reasoning_enabled=req.reasoning_enabled,
            reasoning_effort=req.reasoning_effort,
        )
        rem = billing.settle(billed_tok, note=f"stream:{note_model}")
        return rem, billed_tok, r_mult

    if req.stream:
        preopened_stream = None
        if q_ticket.granted and not open_mcp_active:
            try:
                preopened_stream = rt.cpp_chat_completion_stream(req.model_dump())
            except Exception as exc:
                q_ticket.release()
                billing.release("cpp_preopen_error")
                raise HTTPException(status_code=503, detail=f"engine/cpp unavailable: {exc}") from exc

        def cpp_event_stream():
            generated_chunks = 0
            generated_chars = 0
            reported_usage: dict[str, Any] | None = None
            last_model_id = cpp_label
            stream_t0 = time.perf_counter()
            p1_prompt_tok = 0
            p1_comp_tok = 0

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
                        mcp_res = rt.run_model_controlled_mcp(
                            active_payload,
                            llm_complete_fn=rt.cpp_chat_completion,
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
                            try:
                                m_out = _execute_unified_media_action(
                                    rt,
                                    media_call=mcp_res["media_action"],
                                    req=req,
                                    last_user_text=last_user_raw,
                                    billing=billing,
                                    release_q_fn=q_ticket.release,
                                )
                            except HTTPException as exc:
                                billing.release("media_action_error")
                                yield f"data: {json.dumps({'error': {'status': exc.status_code, 'detail': exc.detail}})}\n\n"
                                yield "data: [DONE]\n\n"
                                return
                            u_out = _studio_usage_from_media(m_out, int(tele.get("phase1_prompt_tokens") or 0))
                            yield f"data: {json.dumps({'id': f'studio-{uuid.uuid4().hex[:10]}', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': cpp_label, 'tool_executions': [m_out['tool_record']], 'stickers': [m_out['sticker']], 'choices': [{'index': 0, 'delta': {'content': m_out['caption']}, 'finish_reason': 'stop'}], 'usage': u_out})}\n\n"
                            yield "data: [DONE]\n\n"
                            return
                        if mcp_res.get("direct_response") is not None:
                            dr = mcp_res["direct_response"]
                            dr_txt = (((dr.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                            dr_u = dr.get("usage") or {}
                            tot = int(dr_u.get("total_tokens") or (prompt_est + max(1, len(dr_txt) // 4)))
                            rem, billed_tok, r_mult = _debit_cpp(tot, f"{cpp_label}:mcp_direct")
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
                    raw_stream = rt.cpp_chat_completion_stream(active_payload)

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
                        if not billing.debited and (generated_chunks > 0 or reported_usage is not None):
                            u = reported_usage or {}
                            p_tok = int(u.get("prompt_tokens") or prompt_est) + p1_prompt_tok
                            c_tok = int(u.get("completion_tokens") or max(1, generated_chunks, generated_chars // 4)) + p1_comp_tok
                            tot = int(p_tok + c_tok)
                            elapsed = max(time.perf_counter() - stream_t0, 1e-3)
                            tps = round(c_tok / elapsed, 1)
                            rem, billed_tok, r_mult = _debit_cpp(tot, last_model_id)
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
                        rem, billed_tok, r_mult = _debit_cpp(tot, last_model_id)
                        reported_usage["billed_tokens"] = billed_tok
                        reported_usage["reasoning_multiplier"] = r_mult
                        if rem is not None:
                            reported_usage["remaining_tokens"] = rem
                        chunk["usage"] = reported_usage
                    yield f"data: {json.dumps(chunk)}\n\n"
            finally:
                if not billing.debited and billing.meter_user is not None and generated_chunks > 0:
                    est_comp = max(1, generated_chunks, generated_chars // 4)
                    _debit_cpp(prompt_est + p1_prompt_tok + est_comp + p1_comp_tok, f"{last_model_id}:partial")
                q_ticket.release()
                billing.release("" if billing.debited else "stream_aborted_empty")

        return StreamingResponse(cpp_event_stream(), media_type="text/event-stream")

    try:
        while not q_ticket.wait_slice(timeout_sec=1.0):
            pass
        active_payload = req.model_dump()
        mcp_res: dict[str, Any] | None = None
        p1_prompt_tok = 0
        p1_comp_tok = 0
        if open_mcp_active:
            mcp_res = rt.run_model_controlled_mcp(
                active_payload,
                llm_complete_fn=rt.cpp_chat_completion,
                studio_mode=str(req.studio_mode or "chat"),
                is_admin=is_admin_caller,
                approved=bool(req.open_mcp_approved),
                gateway=open_mcp_gw,
                privacy_mode=mcp_privacy,
            )
            if mcp_res.get("media_action") is not None:
                m_out = _execute_unified_media_action(
                    rt,
                    media_call=mcp_res["media_action"],
                    req=req,
                    last_user_text=last_user_raw,
                    billing=billing,
                    release_q_fn=q_ticket.release,
                )
                billing.release("")
                u_out = _studio_usage_from_media(m_out, int((mcp_res.get("telemetry") or {}).get("phase1_prompt_tokens") or 0))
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
                res = rt.cpp_chat_completion(mcp_res["prepared_payload"])
        else:
            res = rt.cpp_chat_completion(active_payload)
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
        rem_bal = billing.settle(billed_tok, note=f"chat:{cpp_label}")
        if rem_bal is not None:
            usage_out["remaining_tokens"] = rem_bal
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
        billing.release("cpp_http_exc")
        raise
    except Exception as exc:
        billing.release("cpp_error")
        raise HTTPException(status_code=503, detail=f"engine/cpp unavailable: {exc}") from exc
    finally:
        q_ticket.release()
        billing.release("" if billing.reservation_id == "" else "cpp_incomplete")


def _handle_pytorch_backend(
    rt: Any,
    *,
    req: ChatCompletionRequest,
    billing: _ChatBillingSession,
    prompt_text: str,
    prompt_est: int,
) -> Any:
    if rt.model_hook.model is None:
        billing.release("no_pytorch_model")
        raise HTTPException(status_code=503, detail="No PyTorch checkpoint loaded. Call POST /api/models/load first.")

    req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    model_id = rt.model_hook.model_id

    if req.stream:
        def event_stream():
            generated_chunks = 0
            try:
                for ev in rt.model_hook.generate_stream(
                    prompt_text,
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
                        rem = billing.settle(total_tok, note=f"stream:{model_id}")
                        if rem is not None:
                            usage_obj["remaining_tokens"] = rem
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
                if not billing.debited and billing.meter_user is not None and generated_chunks > 0:
                    billing.settle(prompt_est + generated_chunks, note=f"stream:{model_id}:partial")
                billing.release("" if billing.debited else "pytorch_empty_stream")

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    try:
        res = rt.model_hook.generate(
            prompt_text,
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
        rem = billing.settle(total_tok, note=f"chat:{model_id}")
        if rem is not None:
            usage_obj["remaining_tokens"] = rem
    finally:
        billing.release("pytorch_error" if billing.reservation_id else "")

    return {
        "id": req_id,
        "object": "chat.completion",
        "created": created,
        "model": model_id,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": res["text"].strip()}, "finish_reason": "stop"}],
        "usage": usage_obj,
    }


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

    @router.post("/v1/chat/completions")
    def chat_completions(
        req: ChatCompletionRequest,
        request: Request,
        authorization: str | None = Header(default=None),
        symon_session: str | None = Cookie(default=None),
    ):
        user, is_admin_caller = _authenticate_chat_caller(rt, request, authorization, symon_session)
        last_user_raw = _extract_last_user_text(req.messages)
        is_free_suggest_turn = bool(re.match(r"^\s*/suggest(?:\s+|$)", last_user_raw, re.IGNORECASE))

        billing = _ChatBillingSession(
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
        open_mcp_active = (
            backend == "cpp"
            and mcp_privacy != "offline"
            and req.use_open_mcp is not False
            and os.environ.get("SYMON_OPEN_MCP_ENABLED", "1") != "0"
            and (req.use_open_mcp is True or rt.should_use_openweight_chat(requested_model=req.model))
        )
        open_mcp_web_ready = bool(
            open_mcp_active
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
        )
        if upstream_connector is not None:
            return _handle_connector_response(
                rt,
                req=req,
                upstream_connector=upstream_connector,
                user=user,
                billing=billing,
                active_model_label=meta["active_model_label"],
            )

        if backend == "cpp":
            return _handle_cpp_backend(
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

        return _handle_pytorch_backend(
            rt,
            req=req,
            billing=billing,
            prompt_text=prompt_text,
            prompt_est=prompt_est,
        )

    return router
