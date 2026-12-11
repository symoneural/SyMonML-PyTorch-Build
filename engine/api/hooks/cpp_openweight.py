"""
engine/api/hooks/cpp_openweight.py — Open-Weight Chat-Template Bridge for :9200
==================================================================================
Bridges SyMoNeuRaL's OpenAI-compatible API gateway cleanly to Open-Weight GGUFs
(such as Apache-2.0 `symon-gpt-20b-MXFP4.gguf` / `Qwen3` / `Mistral` on CPU :9200)
via native llama-server `/v1/chat/completions`, while delegating seamlessly back
to `cpp_hook.py`'s `/v1/completions` formatter for first-party `Symon-322M` GGUFs
and unit-test fixtures (`symon-test-fake`, `fake-model`).
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
import uuid
from collections.abc import Iterator
from typing import Any

from hooks.chat_guard import (
    RAW_CONTROL_TAGS,
    StreamingStopGuard,
    contains_unverified_tool_claim,
    strip_at_stop,
)
from hooks.cpp_hook import (
    cpp_chat_completion as legacy_cpp_chat_completion,
    cpp_chat_completion_stream as legacy_cpp_chat_completion_stream,
    cpp_models,
)

OPENWEIGHT_MODEL_HINTS = (
    "gpt-oss",
    "symon-gpt-20b",
    "qwen",
    "mistral",
    "devstral",
    "llama-3",
    "llama3",
    "gemma",
    "deepseek",
)

GROUNDED_PROSE_FALLBACK = (
    "\n\n[Note: This response ran without a verified live web or external connector execution in this request.]"
)


def _cpp_base() -> str:
    return os.environ.get("CPP_BASE_URL", "http://127.0.0.1:9200").rstrip("/")


def should_use_openweight_chat(models_resp: dict[str, Any] | None = None, requested_model: str | None = None) -> bool:
    """Return True when :9200 serves an open-weight chat-template GGUF, False for 322M or test mocks."""
    mode = os.environ.get("SYMON_CPP_CHAT_API", "auto").strip().lower()
    if mode == "chat":
        return True
    if mode == "completions":
        return False

    candidates: list[str] = []
    if requested_model:
        candidates.append(str(requested_model).lower())
    resp = models_resp if models_resp is not None else cpp_models()
    for item in (resp.get("data") or []):
        mid = str(item.get("id") or "").lower()
        if mid:
            candidates.append(mid)

    if any("symon-test" in c or "fake" in c or "322m" in c for c in candidates):
        if not any(hint in c for c in candidates for hint in OPENWEIGHT_MODEL_HINTS):
            return False

    return any(hint in c for c in candidates for hint in OPENWEIGHT_MODEL_HINTS)


def _prepare_chat_body(payload: dict[str, Any], *, stream: bool) -> dict[str, Any]:
    messages = [
        {"role": str(m.get("role") or "user"), "content": str(m.get("content") or "")}
        for m in (payload.get("messages") or [])
        if str(m.get("content") or "").strip()
    ]
    body: dict[str, Any] = {
        "messages": messages or [{"role": "user", "content": "Hello"}],
        "max_tokens": int(payload.get("max_tokens") or 512),
        "temperature": float(payload.get("temperature") if payload.get("temperature") is not None else 0.2),
        "top_p": float(payload.get("top_p") if payload.get("top_p") is not None else 0.9),
        "stream": stream,
    }
    effort = os.environ.get("SYMON_CPP_REASONING_EFFORT", "low").strip().lower()
    if effort in ("none", "minimal", "low", "medium", "high"):
        body["reasoning_effort"] = effort
    return body


def _openweight_chat_completion(payload: dict[str, Any]) -> dict[str, Any]:
    req_body = _prepare_chat_body(payload, stream=False)
    req = urllib.request.Request(
        f"{_cpp_base()}/v1/chat/completions",
        data=json.dumps(req_body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    choices = raw.get("choices") or []
    msg = (choices[0].get("message") or {}) if choices else {}
    content = str(msg.get("content") or "")
    for tag in RAW_CONTROL_TAGS:
        content = content.replace(tag, "")
    content, _, _ = strip_at_stop(content)
    if not payload.get("_connector_verified") and contains_unverified_tool_claim(content):
        content = content.rstrip() + GROUNDED_PROSE_FALLBACK

    timings = raw.get("timings") or {}
    usage = raw.get("usage") or {}
    prompt_tok = int(usage.get("prompt_tokens") or timings.get("prompt_n") or 1)
    comp_tok = int(usage.get("completion_tokens") or timings.get("predicted_n") or max(1, len(content) // 4))
    tps = round(float(timings.get("predicted_per_second") or usage.get("tok_per_sec") or 0.0), 2)

    return {
        "id": raw.get("id") or f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(raw.get("created") or time.time()),
        "model": str(payload.get("model") or raw.get("model") or "symon-pro-20b"),
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": (choices[0].get("finish_reason") or "stop") if choices else "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt_tok,
            "completion_tokens": comp_tok,
            "total_tokens": prompt_tok + comp_tok,
            "tok_per_sec": tps,
        },
    }


def _openweight_chat_completion_stream(payload: dict[str, Any]) -> Iterator[bytes]:
    req_body = _prepare_chat_body(payload, stream=True)
    req = urllib.request.Request(
        f"{_cpp_base()}/v1/chat/completions",
        data=json.dumps(req_body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    model_name = str(payload.get("model") or "symon-pro-20b")
    guard = StreamingStopGuard(RAW_CONTROL_TAGS)
    last_usage: dict[str, Any] | None = None
    last_timings: dict[str, Any] = {}
    emitted_chars = 0

    with urllib.request.urlopen(req, timeout=180) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                ev = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            if isinstance(ev.get("usage"), dict):
                last_usage = ev["usage"]
            if isinstance(ev.get("timings"), dict):
                last_timings = ev["timings"]

            c0 = ((ev.get("choices") or [{}])[0]) if (ev.get("choices")) else {}
            delta = c0.get("delta") or {}
            # Surface assistant content cleanly; keep Harmony internal reasoning tokens silent in customer UI.
            piece = delta.get("content")
            if isinstance(piece, str) and piece:
                safe = guard.feed(piece)
                if safe:
                    emitted_chars += len(safe)
                    chunk = {
                        "id": ev.get("id") or req_id,
                        "object": "chat.completion.chunk",
                        "created": int(ev.get("created") or created),
                        "model": model_name,
                        "choices": [{"index": 0, "delta": {"content": safe}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(chunk)}\n\n".encode("utf-8")
                if guard.stopped:
                    break

    tail = guard.flush()
    if tail:
        emitted_chars += len(tail)
        chunk = {
            "id": req_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model_name,
            "choices": [{"index": 0, "delta": {"content": tail}, "finish_reason": None}],
        }
        yield f"data: {json.dumps(chunk)}\n\n".encode("utf-8")

    p_tok = int((last_usage or {}).get("prompt_tokens") or last_timings.get("prompt_n") or 1)
    c_tok = int((last_usage or {}).get("completion_tokens") or last_timings.get("predicted_n") or max(1, emitted_chars // 4))
    tps = round(float(last_timings.get("predicted_per_second") or 0.0), 2)
    final_chunk = {
        "id": req_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model_name,
        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "total_tokens": p_tok + c_tok,
            "tok_per_sec": tps,
        },
    }
    yield f"data: {json.dumps(final_chunk)}\n\n".encode("utf-8")
    yield b"data: [DONE]\n\n"


def cpp_chat_completion(payload: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a non-streaming completion via :9200 open-weight chat API or legacy 322M path."""
    if should_use_openweight_chat(requested_model=payload.get("model")):
        return _openweight_chat_completion(payload)
    return legacy_cpp_chat_completion(payload)


def cpp_chat_completion_stream(payload: dict[str, Any]) -> Iterator[bytes]:
    """Stream SSE chat chunks via :9200 open-weight chat API or legacy 322M path."""
    if should_use_openweight_chat(requested_model=payload.get("model")):
        return _openweight_chat_completion_stream(payload)
    return legacy_cpp_chat_completion_stream(payload)
