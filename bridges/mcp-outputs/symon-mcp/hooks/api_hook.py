"""
bridges/mcp-outputs/symon-mcp/hooks/api_hook.py — Dual stdio/HTTP Client Hook to engine/api.
Uses stdin/stdout NDJSON ASGI pipe by default (`stdio` mode); uses HTTP only when
`SYMON_API_URL` is explicitly set or runtime `local_transport == "http"`.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[4]
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))


def _use_http() -> bool:
    if os.environ.get("SYMON_API_URL", "").strip():
        return True
    try:
        from engine.api.hooks.transport_switch import get_local_transport

        return get_local_transport() == "http"
    except Exception:
        return False


def api_base_url() -> str:
    if os.environ.get("SYMON_API_URL"):
        return os.environ["SYMON_API_URL"].rstrip("/")
    port_file = STACK_ROOT / "engine" / "api" / "PORT"
    port = port_file.read_text(encoding="utf-8").strip() if port_file.is_file() else "9100"
    return f"http://127.0.0.1:{port}"


def _stdio_req(method: str, path_and_query: str, payload: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
    from portal.stdio_bridge import get_api_stdio_bridge

    path, _, qs = path_and_query.partition("?")
    hdrs: list[tuple[str, str]] = []
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    if body is not None:
        hdrs.append(("Content-Type", "application/json"))
    admin_tok = os.environ.get("SYMON_ADMIN_TOKEN", "").strip()
    if admin_tok:
        hdrs.append(("Authorization", f"Bearer {admin_tok}"))

    status, _resp_hdrs, resp_bytes = get_api_stdio_bridge().request_bytes(
        method=method,
        path=path,
        query_string=qs,
        headers=hdrs,
        body=body,
        timeout=timeout,
    )
    text = resp_bytes.decode("utf-8", errors="replace")
    if status >= 400:
        raise RuntimeError(f"engine/api stdio {status}: {text}")
    return json.loads(text)


def _req(method: str, path: str, payload: dict[str, Any] | None = None, timeout: float = 120.0) -> dict[str, Any]:
    if not _use_http():
        return _stdio_req(method, path, payload, timeout=timeout)

    url = f"{api_base_url()}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    admin_tok = os.environ.get("SYMON_ADMIN_TOKEN", "").strip()
    if admin_tok:
        headers["Authorization"] = f"Bearer {admin_tok}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"engine/api HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"engine/api unreachable at {url}: {exc.reason}") from exc


def health() -> dict[str, Any]:
    return _req("GET", "/health", timeout=5.0)


def chat_completions(
    messages: list[dict[str, Any]],
    max_tokens: int = 160,
    temperature: float = 0.7,
    top_p: float = 0.9,
    backend: str = "pytorch",
) -> dict[str, Any]:
    return _req(
        "POST",
        "/v1/chat/completions",
        {
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": top_p,
            "stream": False,
            "backend": backend,
        },
    )


def teach_correction(
    prompt: str,
    desired_response: str,
    model_reply: str = "",
    tags: str = "",
    apply_update: bool = False,
) -> dict[str, Any]:
    return _req(
        "POST",
        "/api/teach",
        {
            "prompt": prompt,
            "desired_response": desired_response,
            "model_reply": model_reply,
            "source": "mcp",
            "tags": tags,
            "apply_update": apply_update,
        },
    )


def search_memory(query: str = "", limit: int = 20) -> dict[str, Any]:
    qs = urllib.parse.urlencode({"q": query, "limit": limit})
    return _req("GET", f"/api/memory?{qs}", timeout=10.0)


def admin_telemetry() -> dict[str, Any]:
    return _req("GET", "/api/admin/telemetry", timeout=10.0)
