"""
engine/api/hooks/cpp_hook.py — Dedicated HTTP Boundary Hook to engine/cpp (llama-server :9200).
Zero cross-folder Python imports; reads engine/cpp/PORT or CPP_BASE_URL.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path


def _default_cpp_url() -> str:
    if os.environ.get("CPP_BASE_URL"):
        return os.environ["CPP_BASE_URL"].rstrip("/")
    port_file = Path(__file__).resolve().parents[2] / "cpp" / "PORT"
    port = port_file.read_text(encoding="utf-8").strip() if port_file.is_file() else "9200"
    return f"http://127.0.0.1:{port}"


def cpp_health() -> dict:
    base = _default_cpp_url()
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=0.6) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return {"up": resp.status == 200, "url": base, "status_code": resp.status, "body": body[:200]}
    except Exception as exc:
        return {"up": False, "url": base, "detail": str(exc)}


def cpp_models() -> dict:
    base = _default_cpp_url()
    try:
        with urllib.request.urlopen(f"{base}/v1/models", timeout=1.0) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return {"data": []}


def _clean_cpp_payload(payload: dict) -> dict:
    """Strip Symon-only routing keys before forwarding to OpenAI-compatible llama-server."""
    out = {k: v for k, v in payload.items() if k != "backend" and v is not None}
    return out


def cpp_chat_completion(payload: dict) -> dict:
    base = _default_cpp_url()
    clean = _clean_cpp_payload({**payload, "stream": False})
    data = json.dumps(clean).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8"))


def cpp_chat_completion_stream(payload: dict):
    """Stream SSE JSON chunks from engine/cpp llama-server (:9200) with usage reporting."""
    base = _default_cpp_url()
    clean = _clean_cpp_payload(
        {
            **payload,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
    )
    data = json.dumps(clean).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    resp = urllib.request.urlopen(req, timeout=180)

    def _gen():
        try:
            for raw_line in resp:
                yield raw_line
        finally:
            resp.close()

    return _gen()
