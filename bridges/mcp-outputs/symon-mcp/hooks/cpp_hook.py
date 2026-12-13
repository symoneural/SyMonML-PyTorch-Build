"""
bridges/mcp-outputs/symon-mcp/hooks/cpp_hook.py — Dual stdio/HTTP Hook to C++ Engine.
Uses shared IPC (`shared.ipc`) to query `/health` over native stdio/UDS without
crossing Python zone boundaries into `engine/api/hooks/*`, or probes HTTP when
`CPP_BASE_URL` / `local_transport == "http"` is active.
"""

from __future__ import annotations

import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[4]
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))

DEFAULT_STDIO_BIN = STACK_ROOT / "engine" / "cpp" / "build" / "bin" / "symon-stdio"


def _use_http() -> bool:
    if os.environ.get("CPP_BASE_URL", "").strip():
        return True
    try:
        from shared.ipc import get_local_transport

        return get_local_transport() == "http"
    except Exception:
        return False


def cpp_base_url() -> str:
    if os.environ.get("CPP_BASE_URL"):
        return os.environ["CPP_BASE_URL"].rstrip("/")
    port_file = STACK_ROOT / "engine" / "cpp" / "PORT"
    port = port_file.read_text(encoding="utf-8").strip() if port_file.is_file() else "9200"
    return f"http://127.0.0.1:{port}"


def cpp_health() -> dict[str, Any]:
    if not _use_http():
        try:
            import json
            from shared.ipc import get_api_stdio_bridge

            status, _hdrs, body = get_api_stdio_bridge().request_bytes(method="GET", path="/health", timeout=2.0)
            data = json.loads(body.decode("utf-8", errors="replace")) if body else {}
            cpp_info = data.get("cpp") or {}
            return {
                "up": status < 500 and bool(cpp_info.get("up", data.get("loaded", False))),
                "transport": "stdio",
                "binary_present": DEFAULT_STDIO_BIN.is_file(),
                **({k: v for k, v in cpp_info.items() if k != "transport"} if isinstance(cpp_info, dict) else {}),
            }
        except Exception as exc:
            return {
                "up": DEFAULT_STDIO_BIN.is_file(),
                "transport": "stdio",
                "binary_present": DEFAULT_STDIO_BIN.is_file(),
                "detail": str(exc),
            }

    url = f"{cpp_base_url()}/health"
    try:
        with urllib.request.urlopen(url, timeout=0.6) as resp:
            return {"up": resp.status == 200, "transport": "http", "url": cpp_base_url(), "status_code": resp.status}
    except Exception as exc:
        return {"up": False, "transport": "http", "url": cpp_base_url(), "detail": str(exc)}
