"""
engine/api/hooks/cpp_openweight.py — Open-Weight Chat-Template Bridge for :9200
==================================================================================
Bridges SyMoNeuRaL's OpenAI-compatible API gateway cleanly to Open-Weight GGUFs
(such as `Symon 27B` on RTX 5070 Ti :9200) via native llama-server
`/v1/chat/completions`, with Reasoning On/Off + Moderate/High/Ultra effort
controls, while keeping legacy `/v1/completions` routing available for mock tests.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
import uuid
from collections.abc import Iterator
from typing import Any

from engine.api.hooks.chat_guard import (
    RAW_CONTROL_TAGS,
    StreamingStopGuard,
    contains_unverified_tool_claim,
    strip_at_stop,
)
from engine.api.hooks.context_json import concise_system_context
# TEMP-SCAFFOLD(owner=inference-api, exit=remove legacy /v1/completions fallback when 322M/mock tests move to /v1/chat/completions) [TS-01]
from engine.api.hooks.cpp_hook import (
    cpp_chat_completion as legacy_cpp_chat_completion,
    cpp_chat_completion_stream as legacy_cpp_chat_completion_stream,
    cpp_models,
)
from engine.api.hooks.cpp_stdio_client import get_stdio_engine
from engine.api.hooks.transport_switch import get_local_transport

OPENWEIGHT_MODEL_HINTS = (
    "symon-27b",
    "symon 27b",
    "qwen3.8",
    "qwen3.5",
    "qwen3_5",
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


def _strip_control_tags(text: str) -> str:
    cleaned = str(text or "")
    for tag in RAW_CONTROL_TAGS:
        cleaned = cleaned.replace(tag, "")
    return cleaned


import re

_COMPLEX_REASONING_RE = re.compile(
    r"\b(?:prove|proof|derive|derivation|step[\s-]*by[\s-]*step|algorithm|dynamic\s+programming|"
    r"time\s+complexity|refactor|debug|architect(?:ure)?|trade[\s-]*offs?|compare\s+and\s+contrast|"
    r"root\s+cause|optimize|concurrency|deadlock|race\s+condition|probability|combinatorics|"
    r"differential|integral|eigenvalue|matrix|system\s+of\s+equations|puzzle|riddle|paradox|"
    r"implement\s+(?:a|an)\s+|write\s+(?:a|an)\s+(?:complete|production|full)|sql\s+migration)\b",
    re.IGNORECASE,
)


def classify_adaptive_reasoning(messages: list[dict[str, Any]]) -> tuple[str, int]:
    """Choose adaptive omitted-reasoning effort/budget based on prompt complexity.

    Returns `(effort, budget_tokens)`:
      - `("none", 0)` for short conversational, factual, greeting, or post-tool synthesis turns.
      - `("low", 448)` for genuine multi-step math/code/logic/architecture requests.
      - `("medium", 640)` for long multi-constraint analytical or multi-file coding prompts.
    """
    last_user = ""
    for m in reversed(messages or []):
        if str(m.get("role") or "").lower() == "user":
            c = m.get("content")
            if isinstance(c, list):
                last_user = " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict) and p.get("type") == "text").strip()
            else:
                last_user = str(c or "").strip()
            break
    if not last_user:
        return ("none", 0)
    # Strip injected evidence blocks when judging raw user prompt complexity
    raw_user = last_user.split("\n\n<first_party_app_evidence", 1)[0].split("\n\n<open_mcp_evidence", 1)[0].strip()
    hits = len(_COMPLEX_REASONING_RE.findall(raw_user))
    has_code_fence = "```" in raw_user or "\n    " in raw_user
    if (hits >= 2 and len(raw_user) >= 160) or (has_code_fence and len(raw_user) >= 240) or len(raw_user) >= 520:
        return ("medium", int(os.environ.get("SYMON_ADAPTIVE_HEAVY_BUDGET", "640")))
    if hits >= 1 or (has_code_fence and len(raw_user) >= 80) or (len(raw_user) >= 260 and "?" in raw_user):
        return ("low", int(os.environ.get("SYMON_UNIFIED_THINK_BUDGET", "448")))
    return ("none", 0)


def _normalize_reasoning(payload: dict[str, Any]) -> tuple[bool | None, str | None, str]:
    """Normalize explicit caller reasoning controls (`reasoning_enabled`, `reasoning_effort`).

    Returns `(explicit_enabled, llama_effort, raw_tier)`.
    When neither field is provided by a caller, returns `(None, None, "")` so
    unrequested internal reasoning tokens remain hidden from API consumers.
    """
    has_flag = "reasoning_enabled" in payload and payload.get("reasoning_enabled") is not None
    raw_effort = str(payload.get("reasoning_effort") or "").strip().lower()
    if not has_flag and not raw_effort:
        return (None, None, "")

    if (has_flag and not bool(payload.get("reasoning_enabled"))) or raw_effort in ("off", "none", "false", "0"):
        return (False, "none", "off")

    tier_map = {
        "minimal": ("low", "moderate"),
        "low": ("low", "moderate"),
        "moderate": ("low", "moderate"),
        "medium": ("medium", "high"),
        "high": ("medium", "high"),
        "ultra": ("xhigh", "ultra"),
        "xhigh": ("xhigh", "ultra"),
    }
    if raw_effort:
        if raw_effort not in tier_map:
            raise ValueError(
                f"Unsupported reasoning_effort={raw_effort!r}; expected one of "
                f"{sorted((*tier_map.keys(), 'off', 'none'))} (silent fallback refused)"
            )
        llama_effort, tier = tier_map[raw_effort]
        return (True, llama_effort, tier)
    return (True, "low", "moderate")


def payload_contains_images(messages: list[dict[str, Any]]) -> bool:
    """Return True if any message contains multimodal `image_url` content blocks."""
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and str(part.get("type") or "").strip().lower() == "image_url":
                    return True
    return False


def validate_vision_requirements(messages: list[dict[str, Any]], *, has_mtmd: bool) -> None:
    """Fail closed when image content is submitted to a runtime without mmproj/vision loaded."""
    if payload_contains_images(messages) and not has_mtmd:
        raise ValueError(
            "Image input requires a vision projector (mmproj-BF16.gguf), which is unavailable or disabled."
        )


def _sanitize_content(content: Any) -> str | list[dict[str, Any]]:
    """Preserve multimodal text + image_url content blocks cleanly without str() coercion."""
    if isinstance(content, list):
        parts: list[dict[str, Any]] = []
        for item in content:
            if not isinstance(item, dict):
                continue
            ptype = str(item.get("type") or "").strip().lower()
            if ptype == "text":
                txt = str(item.get("text") or "")
                if txt.strip():
                    parts.append({"type": "text", "text": txt})
            elif ptype == "image_url":
                img_obj = item.get("image_url")
                url = str(img_obj.get("url") or "") if isinstance(img_obj, dict) else str(img_obj or "")
                if url:
                    parts.append({"type": "image_url", "image_url": {"url": url}})
        return parts
    return str(content or "")


def _prepare_chat_body(payload: dict[str, Any], *, stream: bool) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    for m in (payload.get("messages") or []):
        c = _sanitize_content(m.get("content"))
        if (isinstance(c, str) and c.strip()) or (isinstance(c, list) and len(c) > 0):
            messages.append({"role": str(m.get("role") or "user"), "content": c})
    if not messages:
        messages = [{"role": "user", "content": "Hello"}]
    if os.environ.get("SYMON_INJECT_JSON_CONTEXT", "1") == "1":
        sys_base = concise_system_context()
        if messages and str(messages[0].get("role") or "").lower() == "system":
            existing_sys = str(messages[0].get("content") or "").strip()
            if "You are Symon 27B" not in existing_sys:
                messages[0] = {
                    "role": "system",
                    "content": f"{sys_base}\n\n{existing_sys}" if existing_sys else sys_base,
                }
        else:
            messages = [{"role": "system", "content": sys_base}] + messages

    unified_guide = (
        "Unified Capabilities Policy:\n"
        "- Chat & Grounding: Answer directly, clearly, and accurately across normal conversation, math, analysis, vision, and tool synthesis. "
        "Never ask the user to switch tabs or modes.\n"
        "- Code Mode & Interactive Artifacts: Output production-ready, accurate code in properly fenced language blocks with concise explanations, "
        "or self-contained HTML/CSS/JS widgets when asked for an interactive tool or app.\n"
        "- Sigil Studio Mode & SVGs: When asked for an SVG, vector art, diagram, logo, icon, crest, or geometric/vector sticker/Symoji, "
        "output ONE complete, self-contained ```svg``` block with `xmlns=\"http://www.w3.org/2000/svg\"`, explicit numeric `viewBox=\"0 0 256 256\"` "
        "(or fitting proportional bounds), transparent outer padding, crisp shapes/strokes, valid closing `</svg>`, and a brief 1-sentence caption after the block."
    )
    if messages and str(messages[0].get("role") or "").lower() == "system":
        cur_sys = str(messages[0].get("content") or "")
        if "Unified Capabilities Policy:" not in cur_sys:
            messages[0] = {"role": "system", "content": f"{cur_sys}\n\n{unified_guide}".strip()}

    req_max = int(payload.get("max_tokens") or 2560)
    r_on, r_effort, r_tier = _normalize_reasoning(payload)
    if r_on is True:
        # Leave generous headroom for final code/SVG/prose AFTER the bounded thinking pass.
        floor = 3584 if r_tier == "ultra" else (2816 if r_tier == "high" else 2304)
        req_max = min(4096, max(req_max, floor))
    elif r_on is None:
        # Thoroughly validated unified default when caller omits reasoning toggles:
        # moderate internal thinking budget (448) + >=2560 total tokens avoids mid-word chops at 1x rate.
        req_max = min(4096, max(req_max, 2560))

    raw_temp = payload.get("temperature")
    eff_temp = 0.45 if raw_temp is None else float(raw_temp)
    if r_on is None and raw_temp is not None and abs(eff_temp - 0.7) < 1e-6:
        eff_temp = 0.45

    body: dict[str, Any] = {
        "messages": messages,
        "max_tokens": req_max,
        "temperature": eff_temp,
        "top_p": float(payload.get("top_p") if payload.get("top_p") is not None else 0.9),
        "stream": stream,
    }
    if r_on is False:
        body["reasoning_effort"] = "none"
        body["reasoning_budget_tokens"] = 0
        body["chat_template_kwargs"] = {"enable_thinking": False}
    elif r_on is True:
        think_budgets = {"moderate": 448, "high": 896, "ultra": 1408}
        body["reasoning_effort"] = r_effort or "medium"
        body["reasoning_budget_tokens"] = think_budgets.get(r_tier, 512)
        body["reasoning_budget_message"] = "\n\nEnough thinking; I will give the final answer cleanly now.\n"
        body["chat_template_kwargs"] = {"enable_thinking": True}
    else:
        adaptive = os.environ.get("SYMON_ADAPTIVE_REASONING", "1").strip().lower() not in ("0", "false", "off")
        explicit_env = os.environ.get("SYMON_CPP_REASONING_EFFORT", "").strip().lower()
        if explicit_env in ("none", "off"):
            effort, budget = "none", 0
        elif adaptive and not explicit_env:
            effort, budget = classify_adaptive_reasoning(messages)
        elif not explicit_env:
            effort = "low"
            budget = int(os.environ.get("SYMON_UNIFIED_THINK_BUDGET", "448"))
        elif explicit_env in ("minimal", "low", "medium", "high"):
            effort = explicit_env
            budget = int(os.environ.get("SYMON_UNIFIED_THINK_BUDGET", "448"))
        else:
            raise ValueError(
                f"Invalid SYMON_CPP_REASONING_EFFORT={explicit_env!r} "
                "(expected none|off|minimal|low|medium|high; silent fallback refused)"
            )
        if effort == "none" or budget <= 0:
            body["reasoning_effort"] = "none"
            body["reasoning_budget_tokens"] = 0
            body["chat_template_kwargs"] = {"enable_thinking": False}
        else:
            body["reasoning_effort"] = effort
            body["reasoning_budget_tokens"] = budget
            body["reasoning_budget_message"] = "\n\nEnough thinking; I will give the final answer cleanly now.\n"
            body["chat_template_kwargs"] = {"enable_thinking": True}
    return body


def resolve_request_reasoning(payload: dict[str, Any]) -> dict[str, Any]:
    """Return exact resolved reasoning parameters for observability and strict verification."""
    r_on, _, r_tier = _normalize_reasoning(payload)
    body = _prepare_chat_body(payload, stream=False)
    return {
        "explicit": r_on is not None,
        "explicit_enabled": r_on,
        "tier": r_tier or ("adaptive" if r_on is None else "off"),
        "reasoning_effort": body["reasoning_effort"],
        "reasoning_budget_tokens": int(body["reasoning_budget_tokens"]),
        "enable_thinking": bool((body.get("chat_template_kwargs") or {}).get("enable_thinking")),
        "max_tokens": int(body["max_tokens"]),
    }


def _use_stdio_inference() -> bool:
    explicit_http = os.environ.get("CPP_BASE_URL", "").strip()
    if explicit_http.startswith(("http://", "https://")):
        return False
    if getattr(urllib.request.urlopen, "__module__", "") != "urllib.request":
        return False
    # Hybrid `uds` keeps native C++/CUDA inference on pure stdio while Portal<->API uses AF_UNIX.
    return get_local_transport() != "http"


def _openweight_chat_completion(payload: dict[str, Any]) -> dict[str, Any]:
    r_on, _, _ = _normalize_reasoning(payload)
    surface_reasoning = bool(r_on is True)
    req_body = _prepare_chat_body(payload, stream=False)
    if _use_stdio_inference():
        eng = get_stdio_engine()
        if payload_contains_images(req_body["messages"]):
            h = eng.health()
            validate_vision_requirements(req_body["messages"], has_mtmd=bool(h.get("has_mtmd")))
        status, raw = eng.request_json("chat_completions", req_body, timeout=180.0)
        if status >= 400 or not isinstance(raw, dict):
            raise RuntimeError(f"symon-stdio error HTTP {status}: {raw}")
    else:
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
    content = _strip_control_tags(str(msg.get("content") or ""))
    content, _, _ = strip_at_stop(content)
    if not payload.get("_connector_verified") and contains_unverified_tool_claim(content):
        content = content.rstrip() + GROUNDED_PROSE_FALLBACK

    reasoning_content = _strip_control_tags(str(msg.get("reasoning_content") or "")) if surface_reasoning else ""
    msg_out: dict[str, Any] = {"role": "assistant", "content": content}
    if surface_reasoning and reasoning_content:
        msg_out["reasoning_content"] = reasoning_content

    timings = raw.get("timings") or {}
    usage = raw.get("usage") or {}
    prompt_tok = int(usage.get("prompt_tokens") or timings.get("prompt_n") or 1)
    comp_tok = int(usage.get("completion_tokens") or timings.get("predicted_n") or max(1, len(content) // 4))
    tps = round(float(timings.get("predicted_per_second") or usage.get("tok_per_sec") or 0.0), 2)

    return {
        "id": raw.get("id") or f"chatcmpl-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(raw.get("created") or time.time()),
        "model": str(payload.get("model") or raw.get("model") or "symon-27b"),
        "choices": [
            {
                "index": 0,
                "message": msg_out,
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
    r_on, _, _ = _normalize_reasoning(payload)
    surface_reasoning = bool(r_on is True)
    req_body = _prepare_chat_body(payload, stream=True)
    req_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    model_name = str(payload.get("model") or "symon-27b")
    guard = StreamingStopGuard(RAW_CONTROL_TAGS)
    last_usage: dict[str, Any] | None = None
    last_timings: dict[str, Any] = {}
    emitted_chars = 0

    def _iter_lines() -> Iterator[bytes]:
        if _use_stdio_inference():
            eng = get_stdio_engine()
            if payload_contains_images(req_body["messages"]):
                h = eng.health()
                validate_vision_requirements(req_body["messages"], has_mtmd=bool(h.get("has_mtmd")))
            yield from eng.stream_sse("chat_completions", req_body, timeout=180.0)
            return
        req = urllib.request.Request(
            f"{_cpp_base()}/v1/chat/completions",
            data=json.dumps(req_body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            for line in resp:
                yield line

    for raw_line in _iter_lines():
        text_chunk = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, (bytes, bytearray)) else str(raw_line)
        for sub in text_chunk.splitlines():
            line = sub.strip()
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
            # Surface thinking trace only when caller explicitly toggled reasoning ON.
            r_piece = delta.get("reasoning_content")
            if surface_reasoning and isinstance(r_piece, str) and r_piece:
                clean_r = _strip_control_tags(r_piece)
                if clean_r:
                    emitted_chars += len(clean_r)
                    chunk_r = {
                        "id": ev.get("id") or req_id,
                        "object": "chat.completion.chunk",
                        "created": int(ev.get("created") or created),
                        "model": model_name,
                        "choices": [{"index": 0, "delta": {"reasoning_content": clean_r}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(chunk_r)}\n\n".encode("utf-8")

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
    # TEMP-SCAFFOLD(owner=inference-api, exit=remove TS-01 completions fallback)
    return legacy_cpp_chat_completion(payload)


def cpp_chat_completion_stream(payload: dict[str, Any]) -> Iterator[bytes]:
    """Stream SSE chat chunks via :9200 open-weight chat API or legacy 322M path."""
    if should_use_openweight_chat(requested_model=payload.get("model")):
        return _openweight_chat_completion_stream(payload)
    # TEMP-SCAFFOLD(owner=inference-api, exit=remove TS-01 completions fallback)
    return legacy_cpp_chat_completion_stream(payload)
