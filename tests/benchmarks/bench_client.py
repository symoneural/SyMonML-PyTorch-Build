"""Shared UDS/STDIO IPC, SSE chat parser, and GPU telemetry helpers for cross-stack benchmarks."""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
for p in (str(REPO_ROOT), str(REPO_ROOT / "engine" / "api")):
    if p not in sys.path:
        sys.path.insert(0, p)

from shared.ipc import (  # noqa: E402
    StdioAsgiProxyClient,
    UdsAsgiProxyClient,
    _UnixHttpConnection,
    get_local_transport,
)

__all__ = [
    "GpuVramSampler",
    "REPO_ROOT",
    "StdioAsgiProxyClient",
    "UdsAsgiProxyClient",
    "_UnixHttpConnection",
    "get_local_transport",
    "percentile",
    "stream_uds_chat",
    "summarize_records",
]


class GpuVramSampler:
    def __init__(self, interval_sec: float = 0.25) -> None:
        self.interval_sec = interval_sec
        self._stop = threading.Event()
        self._samples_vram: list[int] = []
        self._samples_util: list[int] = []
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        def _loop() -> None:
            while not self._stop.is_set():
                try:
                    out = subprocess.check_output(
                        ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                        text=True,
                        timeout=2.0,
                    ).strip()
                    if out:
                        parts = [p.strip() for p in out.splitlines()[0].split(",")]
                        self._samples_vram.append(int(float(parts[0])))
                        self._samples_util.append(int(float(parts[1])))
                except Exception:
                    pass
                self._stop.wait(self.interval_sec)

        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        return {
            "samples": len(self._samples_vram),
            "peak_vram_mib": max(self._samples_vram) if self._samples_vram else 0,
            "mean_vram_mib": round(statistics.mean(self._samples_vram), 1) if self._samples_vram else 0,
            "peak_gpu_util_pct": max(self._samples_util) if self._samples_util else 0,
            "mean_gpu_util_pct": round(statistics.mean(self._samples_util), 1) if self._samples_util else 0,
        }


def percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, int(round((len(s) - 1) * p)))
    return round(s[idx], 3)


def summarize_records(recs: list[dict[str, Any]], wall_sec: float) -> dict[str, Any]:
    ok_recs = [r for r in recs if r.get("status") == 200]
    err_4xx = [r for r in recs if 400 <= int(r.get("status") or 0) < 500]
    err_5xx = [r for r in recs if int(r.get("status") or 0) >= 500 or int(r.get("status") or 0) == 0]
    lats = [float(r["total_sec"]) for r in ok_recs]
    ttfts = [float(r["ttft_ms"]) for r in ok_recs if r.get("ttft_ms") is not None]
    gen_toks = sum(int(r.get("completion_tokens") or 0) for r in ok_recs)
    billed_toks = sum(int(r.get("billed_tokens") or 0) for r in ok_recs)
    return {
        "requests_total": len(recs),
        "ok_200": len(ok_recs),
        "client_4xx": len(err_4xx),
        "server_5xx_or_fail": len(err_5xx),
        "statuses": [r.get("status") for r in recs],
        "wall_sec": round(wall_sec, 3),
        "throughput_rps": round(len(ok_recs) / wall_sec, 3) if wall_sec > 0 else 0.0,
        "agg_decode_tok_s": round(gen_toks / wall_sec, 2) if wall_sec > 0 else 0.0,
        "latency_p50_sec": percentile(lats, 0.50),
        "latency_p95_sec": percentile(lats, 0.95),
        "latency_max_sec": round(max(lats), 3) if lats else 0.0,
        "ttft_p50_ms": percentile(ttfts, 0.50),
        "ttft_p95_ms": percentile(ttfts, 0.95),
        "total_completion_tokens": gen_toks,
        "total_billed_tokens": billed_toks,
        "mean_billed_tokens_per_ok": round(billed_toks / len(ok_recs), 1) if ok_recs else 0.0,
    }


def build_uds_chat_payload(
    *,
    prompt: str,
    model: str | None = None,
    studio_mode: str = "chat",
    reasoning_enabled: bool | None = None,
    reasoning_effort: str | None = None,
    max_tokens: int = 160,
    temperature: float | None = 0.3,
    use_open_mcp: bool = False,
    mcp_privacy_mode: str = "standard",
    idempotency_prefix: str = "bench",
    validate_resolved: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build a non-hardcoded chat payload supporting omitted vs explicit reasoning & strict validation."""
    resolved_model = (model if model is not None else os.environ.get("SYMON_BENCH_MODEL", "")).strip()
    if not resolved_model:
        raise ValueError("Benchmark model must be explicitly supplied via `model=` or SYMON_BENCH_MODEL (no silent fallback).")

    payload: dict[str, Any] = {
        "model": resolved_model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": int(max_tokens),
        "studio_mode": studio_mode,
        "use_open_mcp": bool(use_open_mcp),
        "mcp_privacy_mode": mcp_privacy_mode,
        "idempotency_key": f"{idempotency_prefix}-{uuid.uuid4().hex[:14]}",
        "stream": True,
    }
    if temperature is not None:
        payload["temperature"] = float(temperature)
    if reasoning_enabled is not None:
        payload["reasoning_enabled"] = bool(reasoning_enabled)
    if reasoning_effort is not None:
        payload["reasoning_effort"] = str(reasoning_effort).strip()

    resolved_meta: dict[str, Any] = {"model": resolved_model}
    if validate_resolved:
        api_dir = Path(__file__).resolve().parents[2] / "engine" / "api"
        if str(api_dir) not in sys.path:
            sys.path.insert(0, str(api_dir))
        from hooks.cpp_openweight import resolve_request_reasoning

        resolved_meta["reasoning"] = resolve_request_reasoning(payload)
    return payload, resolved_meta


def stream_uds_chat(
    sock_path: Path,
    cookie_tok: str,
    *,
    prompt: str,
    model: str | None = None,
    studio_mode: str = "chat",
    reasoning_enabled: bool | None = None,
    reasoning_effort: str | None = None,
    max_tokens: int = 160,
    temperature: float | None = 0.3,
    use_open_mcp: bool = False,
    mcp_privacy_mode: str = "standard",
    idempotency_prefix: str = "bench",
    timeout: float = 240.0,
) -> dict[str, Any]:
    """Stream one `/v1/chat/completions` turn over UDS and capture latency, tokens, and text."""
    payload, resolved_meta = build_uds_chat_payload(
        prompt=prompt,
        model=model or os.environ.get("SYMON_BENCH_MODEL", "symon-27b"),
        studio_mode=studio_mode,
        reasoning_enabled=reasoning_enabled,
        reasoning_effort=reasoning_effort,
        max_tokens=max_tokens,
        temperature=temperature,
        use_open_mcp=use_open_mcp,
        mcp_privacy_mode=mcp_privacy_mode,
        idempotency_prefix=idempotency_prefix,
        validate_resolved=True,
    )
    body = json.dumps(payload).encode("utf-8")
    t0 = time.perf_counter()
    conn = _UnixHttpConnection(sock_path, timeout=timeout)
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Cookie": f"symon_session={cookie_tok}",
                "Origin": "https://symoneural.com",
            },
        )
        resp = conn.getresponse()
        if resp.status != 200:
            detail = resp.read().decode("utf-8", "replace")[:300]
            return {
                "status": int(resp.status),
                "total_sec": round(time.perf_counter() - t0, 3),
                "error": detail,
            }

        ttft_ms = None
        finish_reason = None
        queue_wait_sec = 0.0
        tool_count = 0
        content_parts: list[str] = []
        reason_parts: list[str] = []
        usage: dict[str, Any] = {}
        while True:
            ln = resp.readline()
            if not ln:
                break
            s = ln.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            try:
                ev = json.loads(pl)
            except json.JSONDecodeError:
                continue
            if ev.get("queue"):
                queue_wait_sec = float(ev["queue"].get("est_wait_sec") or queue_wait_sec)
            if ev.get("tool_executions"):
                tool_count = len(ev["tool_executions"])
            ch = (ev.get("choices") or [{}])[0]
            if ch.get("finish_reason"):
                finish_reason = ch["finish_reason"]
            delta = ch.get("delta") or {}
            rc = str(delta.get("reasoning_content") or "")
            cc = str(delta.get("content") or "")
            if rc or cc:
                if ttft_ms is None:
                    ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                reason_parts.append(rc)
                content_parts.append(cc)
            if ev.get("usage"):
                usage = ev["usage"]

        content_text = "".join(content_parts)
        reason_text = "".join(reason_parts)
        return {
            "status": 200,
            "total_sec": round(time.perf_counter() - t0, 3),
            "ttft_ms": ttft_ms,
            "finish_reason": finish_reason,
            "queue_est_wait_sec": queue_wait_sec,
            "tool_count": tool_count,
            "text_chars": len(content_text) + len(reason_text),
            "reasoning_chars": len(reason_text),
            "content_text": content_text.strip(),
            "raw_tokens": usage.get("total_tokens"),
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
            "billed_tokens": int(usage.get("billed_tokens") or usage.get("total_tokens") or 0),
            "reasoning_multiplier": usage.get("reasoning_multiplier"),
            "usage": usage,
        }
    finally:
        conn.close()
