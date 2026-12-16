"""Queued C++/CUDA Open MCP chat backend and local PyTorch checkpoint chat backend."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from engine.api.hooks.billing_hook import apply_reasoning_multiplier
from engine.api.hooks.chat_perf_log import mcp_summary, record_turn, user_tag
from engine.api.hooks.nvtx_markers import nvtx_mark, nvtx_pop, nvtx_push, nvtx_range
from engine.api.hooks.queue_guard import QueueBusyError
from engine.api.schemas import ChatCompletionRequest

from .chat_helpers import ChatBillingSession, studio_usage_from_media
from .chat_media_bridge import execute_unified_media_action


def _fallback_decode_tps(
    completion_tokens: int,
    *,
    now: float,
    stream_t0: float,
    first_token_t: float | None,
) -> float:
    """Estimate decode tok/s without diluting by cold model load or prompt prefill."""
    if first_token_t is not None and completion_tokens > 1:
        decode_elapsed = now - first_token_t
        if decode_elapsed >= 0.01:
            return round(completion_tokens / decode_elapsed, 1)
    return round(completion_tokens / max(now - stream_t0, 1e-3), 1)


def handle_cpp_backend(
    rt: Any,
    *,
    req: ChatCompletionRequest,
    user: dict[str, Any] | None,
    is_admin_caller: bool,
    billing: ChatBillingSession,
    cpp_label: str,
    prompt_est: int,
    last_user_raw: str,
    open_mcp_active: bool,
    open_mcp_gw: Any,
    mcp_privacy: str,
) -> Any:
    """Run Symon 27B C++/CUDA inference with queue fairness, Open MCP, and unified studio."""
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
            usage_emitted = False
            last_model_id = cpp_label
            stream_t0 = time.perf_counter()
            first_token_t: float | None = None
            p1_prompt_tok = 0
            p1_comp_tok = 0
            t_request = time.perf_counter()
            perf: dict[str, Any] = {
                "user": user_tag(user),
                "model": cpp_label,
                "reasoning": str(req.reasoning_effort or "auto"),
                "privacy": mcp_privacy,
                "open_mcp": bool(open_mcp_active),
                "path": "stream",
            }
            nvtx_phase_pushed = False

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
                    perf["queue_wait_ms"] = round((stream_t0 - t_request) * 1000.0, 1)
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
                            user_id=int(user["id"]) if user else None,
                            custom_mcp=rt.get_custom_mcp_service(),
                        )
                        tele = mcp_res.get("telemetry") or {}
                        perf["mcp"] = mcp_summary(mcp_res)
                        perf["mcp_ms"] = round((time.perf_counter() - stream_t0) * 1000.0, 1)
                        for sev in mcp_events:
                            yield f"data: {json.dumps({'id': f'mcp-{uuid.uuid4().hex[:8]}', 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': cpp_label, 'mcp_status': sev, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': None}]})}\n\n"
                        if mcp_res.get("tool_executions") or mcp_res.get("app_cards") or mcp_res.get("app_offers") or tele:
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
                            if mcp_res.get("app_offers"):
                                chunk_meta["app_offers"] = mcp_res["app_offers"]
                            yield f"data: {json.dumps(chunk_meta)}\n\n"
                        if mcp_res.get("media_action") is not None:
                            try:
                                m_out = execute_unified_media_action(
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
                            u_out = studio_usage_from_media(m_out, int(tele.get("phase1_prompt_tokens") or 0))
                            perf["path"] = "media"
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
                            perf.update(path="mcp_direct", prompt_tokens=u_out.get("prompt_tokens"),
                                        completion_tokens=u_out.get("completion_tokens"), tok_per_sec=u_out.get("tok_per_sec"))
                            yield f"data: {json.dumps({'id': dr.get('id', f'chatcmpl-{uuid.uuid4().hex[:10]}'), 'object': 'chat.completion.chunk', 'created': int(time.time()), 'model': cpp_label, 'choices': [{'index': 0, 'delta': {'content': dr_txt}, 'finish_reason': 'stop'}], 'usage': u_out})}\n\n"
                            yield "data: [DONE]\n\n"
                            return
                        p1_prompt_tok = int(tele.get("phase1_prompt_tokens") or 0)
                        p1_comp_tok = int(tele.get("phase1_completion_tokens") or 0)
                        active_payload = mcp_res["prepared_payload"]
                    nvtx_phase_pushed = nvtx_push("symon.prefill")
                    raw_stream = rt.cpp_chat_completion_stream(active_payload)
                else:
                    nvtx_phase_pushed = nvtx_push("symon.prefill")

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
                        if not usage_emitted and (generated_chunks > 0 or reported_usage is not None):
                            u = reported_usage or {}
                            p_tok = int(u.get("prompt_tokens") or prompt_est) + p1_prompt_tok
                            c_tok = int(u.get("completion_tokens") or max(1, generated_chunks, generated_chars // 4)) + p1_comp_tok
                            tot = int(p_tok + c_tok)
                            raw_tps = float(u.get("tok_per_sec") or 0.0)
                            tps = (
                                raw_tps
                                if raw_tps > 0.0
                                else _fallback_decode_tps(
                                    c_tok,
                                    now=time.perf_counter(),
                                    stream_t0=stream_t0,
                                    first_token_t=first_token_t,
                                )
                            )
                            rem, billed_tok, r_mult = _debit_cpp(tot, last_model_id)
                            usage_out: dict[str, Any] = {
                                "prompt_tokens": p_tok,
                                "completion_tokens": c_tok,
                                "total_tokens": tot,
                                "billed_tokens": billed_tok,
                                "reasoning_multiplier": r_mult,
                                "tok_per_sec": tps,
                            }
                            usage_emitted = True
                            perf.update(prompt_tokens=p_tok, completion_tokens=c_tok, tok_per_sec=tps)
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
                            if "ttft_ms" not in perf:
                                first_token_t = time.perf_counter()
                                perf["ttft_ms"] = round((first_token_t - stream_t0) * 1000.0, 1)
                                if nvtx_phase_pushed:
                                    nvtx_pop()
                                    nvtx_phase_pushed = False
                                    nvtx_mark("symon.first_token")
                                    with nvtx_range("symon.first_token"):
                                        pass
                                    nvtx_phase_pushed = nvtx_push("symon.decode")
                            generated_chunks += 1
                            generated_chars += len(txt)
                    if chunk.get("usage"):
                        reported_usage = dict(chunk["usage"])
                        p_tok = int(reported_usage.get("prompt_tokens") or prompt_est) + p1_prompt_tok
                        c_tok = int(reported_usage.get("completion_tokens") or max(1, generated_chunks, generated_chars // 4)) + p1_comp_tok
                        tot = int(p_tok + c_tok)
                        reported_usage["prompt_tokens"] = p_tok
                        reported_usage["completion_tokens"] = c_tok
                        reported_usage["total_tokens"] = tot
                        raw_tps = float(reported_usage.get("tok_per_sec") or 0.0)
                        reported_usage["tok_per_sec"] = (
                            raw_tps
                            if raw_tps > 0.0
                            else _fallback_decode_tps(
                                c_tok,
                                now=time.perf_counter(),
                                stream_t0=stream_t0,
                                first_token_t=first_token_t,
                            )
                        )
                        perf.update(prompt_tokens=p_tok, completion_tokens=c_tok, tok_per_sec=reported_usage["tok_per_sec"])
                        rem, billed_tok, r_mult = _debit_cpp(tot, last_model_id)
                        usage_emitted = True
                        reported_usage["billed_tokens"] = billed_tok
                        reported_usage["reasoning_multiplier"] = r_mult
                        if rem is not None:
                            reported_usage["remaining_tokens"] = rem
                        chunk["usage"] = reported_usage
                    yield f"data: {json.dumps(chunk)}\n\n"
            except Exception as exc:
                raw_detail = str(exc).strip() or exc.__class__.__name__
                if "out of memory" in raw_detail.lower() or "cudamalloc" in raw_detail.lower():
                    safe_detail = "Symon 27B ran out of GPU memory while loading. Please retry in a moment."
                elif "timed out" in raw_detail.lower():
                    safe_detail = "Symon 27B timed out while warming up. Please retry."
                else:
                    safe_detail = f"Inference engine error: {raw_detail[:240]}"
                perf.update(path="error", error=safe_detail[:160])
                yield f"data: {json.dumps({'error': {'status': 503, 'detail': safe_detail}})}\n\n"
                yield "data: [DONE]\n\n"
            finally:
                if nvtx_phase_pushed:
                    nvtx_pop()
                    nvtx_phase_pushed = False
                if not billing.debited and billing.meter_user is not None and generated_chunks > 0:
                    est_comp = max(1, generated_chunks, generated_chars // 4)
                    _debit_cpp(prompt_est + p1_prompt_tok + est_comp + p1_comp_tok, f"{last_model_id}:partial")
                    perf["path"] = "aborted"
                perf["total_ms"] = round((time.perf_counter() - t_request) * 1000.0, 1)
                perf["output_chars"] = generated_chars
                record_turn(perf)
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
                user_id=int(user["id"]) if user else None,
                custom_mcp=rt.get_custom_mcp_service(),
            )
            if mcp_res.get("media_action") is not None:
                m_out = execute_unified_media_action(
                    rt,
                    media_call=mcp_res["media_action"],
                    req=req,
                    last_user_text=last_user_raw,
                    billing=billing,
                    release_q_fn=q_ticket.release,
                )
                billing.release("")
                u_out = studio_usage_from_media(m_out, int((mcp_res.get("telemetry") or {}).get("phase1_prompt_tokens") or 0))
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
                with nvtx_range("symon.prefill_decode"):
                    res = rt.cpp_chat_completion(mcp_res["prepared_payload"])
        else:
            with nvtx_range("symon.prefill_decode"):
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
            if mcp_res.get("app_offers"):
                res["app_offers"] = mcp_res["app_offers"]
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


def handle_pytorch_backend(
    rt: Any,
    *,
    req: ChatCompletionRequest,
    billing: ChatBillingSession,
    prompt_text: str,
    prompt_est: int,
) -> Any:
    """Run loaded in-process PyTorch checkpoint generation over SSE or JSON."""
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
