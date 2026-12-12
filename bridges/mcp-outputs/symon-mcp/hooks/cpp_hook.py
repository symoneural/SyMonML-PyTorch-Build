"""
bridges/mcp-outputs/symon-mcp/hooks/cpp_hook.py — Dual stdio/HTTP Hook to C++ Engine.
Uses native `symon-stdio` health check in `stdio` mode (zero local TCP ports),
or HTTP probe when `CPP_BASE_URL` / `local_transport == "http"` is set.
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


def _use_http() -> bool:
    if os.environ.get("CPP_BASE_URL", "").strip():
        return True
    try:
        from engine.api.hooks.transport_switch import get_local_transport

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
            from engine.api.hooks.cpp_stdio_client import get_stdio_engine

            eng = get_stdio_engine()
            return eng.health()
        except Exception as exc:
            return {"up": False, "transport": "stdio", "detail": str(exc)}

    url = f"{cpp_base_url()}/health"
    try:
        with urllib.request.urlopen(url, timeout=0.6) as resp:
            return {"up": resp.status == 200, "transport": "http", "url": cpp_base_url(), "status_code": resp.status}
    except Exception as exc:
        return {"up": False, "transport": "http", "url": cpp_base_url(), "detail": str(exc)}
