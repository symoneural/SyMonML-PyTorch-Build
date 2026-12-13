"""
engine/api/hooks/cpp_hook.py — Dedicated HTTP Boundary Hook to engine/cpp (llama-server :9200).
Zero cross-folder Python imports; reads engine/cpp/PORT or CPP_BASE_URL.

Routes chat requests to llama-server's `/v1/completions` endpoint using Symon's native
`User: ...\\nAssistant:` prompt format, explicit stop sequences, and `StreamingStopGuard`
so llama-server never injects foreign ChatML `<|im_start|>`/`<|im_end|>` control tags into
GPT-2-tokenized Symon models.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from hooks.chat_guard import (
    NATIVE_STOP_SEQUENCES,
    UNVERIFIED_TOOL_CLAIM_NOTICE,
    StreamingStopGuard,
    contains_unverified_tool_claim,
    format_symon_prompt,
    strip_at_stop,
)
from hooks.cpp_stdio_client import get_stdio_engine
from hooks.transport_switch import get_local_transport


def _use_stdio_inference() -> bool:
    explicit_http = os.environ.get("CPP_BASE_URL", "").strip()
    if explicit_http.startswith(("http://", "https://")):
        return False
    # Preserve mock-based unit tests that patch urllib.request.urlopen without setting CPP_BASE_URL.
    if getattr(urllib.request.urlopen, "__module__", "") != "urllib.request":
        return False
    return get_local_transport() != "http"


def _urlopen(req_or_url: urllib.request.Request | str, *, timeout: float):
    url = req_or_url.full_url if isinstance(req_or_url, urllib.request.Request) else req_or_url
    has_proxy = any(os.environ.get(k) for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"))
    if has_proxy and url.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req_or_url, timeout=timeout)
    return urllib.request.urlopen(req_or_url, timeout=timeout)


def _default_cpp_url() -> str:
    if os.environ.get("CPP_BASE_URL"):
        return os.environ["CPP_BASE_URL"].rstrip("/")
    port_file = Path(__file__).resolve().parents[2] / "cpp" / "PORT"
    port = port_file.read_text(encoding="utf-8").strip() if port_file.is_file() else "9200"
    return f"http://127.0.0.1:{port}"


def cpp_health() -> dict:
    if _use_stdio_inference():
        return get_stdio_engine().health()
    base = _default_cpp_url()
    try:
        with _urlopen(f"{base}/health", timeout=0.6) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return {"up": resp.status == 200, "transport": "http", "url": base, "status_code": resp.status, "body": body[:200]}
    except Exception as exc:
        return {"up": False, "transport": "http", "url": base, "detail": str(exc)}


def cpp_models() -> dict:
    if _use_stdio_inference():
        return get_stdio_engine().models()
    base = _default_cpp_url()
    try:
        with _urlopen(f"{base}/v1/models", timeout=1.0) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return {"data": []}


def _merge_stops(extra: Any) -> list[str]:
    merged = list(NATIVE_STOP_SEQUENCES)
    if isinstance(extra, str) and extra:
        if extra not in merged:
            merged.append(extra)
    elif isinstance(extra, (list, tuple)):
        for item in extra:
            if isinstance(item, str) and item and item not in merged:
                merged.append(item)
    return merged


def _build_completion_payload(payload: dict, *, stream: bool) -> tuple[dict, list[str]]:
    """Build a llama-server `/v1/completions` payload with native prompt & stop markers."""
    messages = payload.get("messages") or []
    prompt = payload.get("prompt") if not messages else format_symon_prompt(messages)
    stops = _merge_stops(payload.get("stop"))
    out: dict[str, Any] = {
        "prompt": prompt or "User: Hello\nAssistant:",
        "max_tokens": int(payload.get("max_tokens") or 160),
        "temperature": float(payload["temperature"]) if payload.get("temperature") is not None else 0.7,
        "top_p": float(payload["top_p"]) if payload.get("top_p") is not None else 0.9,
        "repeat_penalty": float(payload["repeat_penalty"]) if payload.get("repeat_penalty") is not None else 1.15,
        "stop": stops,
        "stream": stream,
    }
    if stream:
        out["stream_options"] = {"include_usage": True}
    return out, stops


def _usage_from_raw(raw: dict[str, Any]) -> dict[str, Any]:
    """Return OpenAI usage metrics, synthesizing counts from native llama `timings` when absent."""
    usage = dict(raw.get("usage") or {})
    timings = raw.get("timings")
    if not usage and isinstance(timings, dict):
        prompt_n = int(timings.get("prompt_n") or raw.get("tokens_evaluated") or 0)
        pred_n = int(timings.get("predicted_n") or raw.get("tokens_predicted") or 0)
        if prompt_n or pred_n:
            usage = {
                "prompt_tokens": prompt_n,
                "completion_tokens": pred_n,
                "total_tokens": prompt_n + pred_n,
            }
    return usage


def cpp_chat_completion(payload: dict) -> dict:
    clean, stops = _build_completion_payload(payload, stream=False)
    if _use_stdio_inference():
        status, raw = get_stdio_engine().request_json("completions", clean, timeout=180.0)
        if status >= 400 or not isinstance(raw, dict):
            raise RuntimeError(f"symon-stdio error HTTP {status}: {raw}")
    else:
        base = _default_cpp_url()
        data = json.dumps(clean).encode("utf-8")
        req = urllib.request.Request(
            f"{base}/v1/completions",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with _urlopen(req, timeout=180) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

    choices = raw.get("choices") or []
    if choices:
        raw_choice = choices[0] or {}
        raw_text = str(raw_choice.get("text") or (raw_choice.get("message") or {}).get("content") or "")
        default_fr = raw_choice.get("finish_reason") or "stop"
    else:
        raw_text = str(raw.get("content") or "")
        default_fr = "length" if raw.get("stop_type") == "limit" else "stop"

    clean_text, hit_stop, _ = strip_at_stop(raw_text, stops)
    finish_reason = "stop" if hit_stop else default_fr
    if contains_unverified_tool_claim(clean_text):
        clean_text = UNVERIFIED_TOOL_CLAIM_NOTICE
        finish_reason = "stop"
    return {
        "id": raw.get("id") or f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(raw.get("created") or time.time()),
        "model": raw.get("model") or "symon-cpp",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": clean_text.strip()},
                "finish_reason": finish_reason,
            }
        ],
        "usage": _usage_from_raw(raw),
    }


def cpp_chat_completion_stream(payload: dict):
    """Stream OpenAI chat.completion.chunk SSE lines via local stdio or HTTP `/v1/completions`
    filtered through `StreamingStopGuard` so raw control tags or stop sequences split
    across chunk boundaries can never leak."""
    clean, stops = _build_completion_payload(payload, stream=True)
    use_stdio = _use_stdio_inference()
    resp = None
    if not use_stdio:
        base = _default_cpp_url()
        data = json.dumps(clean).encode("utf-8")
        req = urllib.request.Request(
            f"{base}/v1/completions",
            data=data,
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method="POST",
        )
        resp = _urlopen(req, timeout=180)

    def _gen():
        guard = StreamingStopGuard(stops, strip_leading_space=True)
        req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())
        model_id = "symon-cpp"
        last_finish_reason = "stop"
        done_emitted = False
        emitted_text = ""

        try:
            line_iter = (
                (
                    sub.encode("utf-8")
                    for pkt in get_stdio_engine().stream_sse("completions", clean, timeout=180.0)
                    for sub in pkt.decode("utf-8", errors="replace").splitlines(keepends=True)
                )
                if use_stdio
                else resp
            )
            for raw_line in line_iter:
                text_line = (
                    raw_line.decode("utf-8", errors="replace")
                    if isinstance(raw_line, (bytes, bytearray))
                    else str(raw_line)
                )
                stripped = text_line.strip()
                if not stripped or not stripped.startswith("data:"):
                    continue
                payload_str = stripped[5:].strip()
                if payload_str == "[DONE]":
                    tail = guard.flush()
                    if tail:
                        chunk_out = {
                            "id": req_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_id,
                            "choices": [{"index": 0, "delta": {"content": tail}, "finish_reason": None}],
                        }
                        yield f"data: {json.dumps(chunk_out)}\n\n".encode("utf-8")
                    yield b"data: [DONE]\n\n"
                    done_emitted = True
                    break

                try:
                    src = json.loads(payload_str)
                except json.JSONDecodeError:
                    continue

                if src.get("id"):
                    req_id = str(src["id"])
                if src.get("created"):
                    created = int(src["created"])
                if src.get("model"):
                    model_id = str(src["model"])

                src_choices = src.get("choices") or []
                usage = _usage_from_raw(src) or None
                raw_delta = ""
                fr = None
                if src_choices:
                    c0 = src_choices[0]
                    if "text" in c0 and c0.get("text") is not None:
                        raw_delta = str(c0.get("text") or "")
                    else:
                        raw_delta = str((c0.get("delta") or {}).get("content") or "")
                    fr = c0.get("finish_reason")
                    if fr:
                        last_finish_reason = str(fr)
                elif "content" in src:
                    raw_delta = str(src.get("content") or "")
                    if src.get("stop"):
                        fr = "length" if src.get("stop_type") == "limit" else "stop"
                        last_finish_reason = fr

                safe_text = guard.feed(raw_delta) if raw_delta else ""
                if safe_text:
                    if contains_unverified_tool_claim(emitted_text + safe_text):
                        notice_txt = (
                            f"\n\n{UNVERIFIED_TOOL_CLAIM_NOTICE}"
                            if emitted_text
                            else UNVERIFIED_TOOL_CLAIM_NOTICE
                        )
                        chunk_out = {
                            "id": req_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_id,
                            "choices": [{"index": 0, "delta": {"content": notice_txt}, "finish_reason": None}],
                        }
                        yield f"data: {json.dumps(chunk_out)}\n\n".encode("utf-8")
                        stop_chunk: dict[str, Any] = {
                            "id": req_id,
                            "object": "chat.completion.chunk",
                            "created": created,
                            "model": model_id,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                        }
                        if usage:
                            stop_chunk["usage"] = usage
                        yield f"data: {json.dumps(stop_chunk)}\n\n".encode("utf-8")
                        yield b"data: [DONE]\n\n"
                        done_emitted = True
                        break
                    emitted_text += safe_text
                    chunk_out = {
                        "id": req_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model_id,
                        "choices": [{"index": 0, "delta": {"content": safe_text}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(chunk_out)}\n\n".encode("utf-8")

                if guard.stopped:
                    stop_chunk: dict[str, Any] = {
                        "id": req_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model_id,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    }
                    if usage:
                        stop_chunk["usage"] = usage
                    yield f"data: {json.dumps(stop_chunk)}\n\n".encode("utf-8")
                    yield b"data: [DONE]\n\n"
                    done_emitted = True
                    break

                if usage or fr:
                    if fr:
                        tail = guard.flush()
                        if tail:
                            tail_chunk = {
                                "id": req_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model_id,
                                "choices": [{"index": 0, "delta": {"content": tail}, "finish_reason": None}],
                            }
                            yield f"data: {json.dumps(tail_chunk)}\n\n".encode("utf-8")
                    meta_chunk: dict[str, Any] = {
                        "id": req_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model_id,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": fr or last_finish_reason}],
                    }
                    if usage:
                        meta_chunk["usage"] = usage
                    yield f"data: {json.dumps(meta_chunk)}\n\n".encode("utf-8")

            if not done_emitted:
                tail = guard.flush()
                if tail:
                    tail_chunk = {
                        "id": req_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model_id,
                        "choices": [{"index": 0, "delta": {"content": tail}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(tail_chunk)}\n\n".encode("utf-8")
                yield b"data: [DONE]\n\n"
        finally:
            if resp is not None:
                resp.close()

    return _gen()
