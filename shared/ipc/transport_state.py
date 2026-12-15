"""Canonical machine-local transport mode (`stdio` / `uds` / `http`) and shared path helpers."""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

STACK_ROOT = Path(__file__).resolve().parents[2]
PORTAL_DIR = STACK_ROOT / "portal"
API_STDIO_SCRIPT = STACK_ROOT / "engine" / "api" / "stdio_server.py"
MCP_STDIO_SCRIPT = STACK_ROOT / "bridges" / "mcp-outputs" / "symon-mcp" / "stdio_server.py"
STATE_PATH = STACK_ROOT / "engine" / "api" / "data" / "local_transport.json"
DEFAULT_UDS_SOCKET = STACK_ROOT / "engine" / "api" / "data" / "symon-api.sock"
DEFAULT_UDS_PATH = DEFAULT_UDS_SOCKET
VALID_MODES = ("stdio", "uds", "http")
_LOCK = threading.RLock()


def resolve_symon_python() -> str:
    """Return the preferred `.venv` interpreter inside SymonStack before `sys.executable`."""
    for cand in (
        PORTAL_DIR / ".venv" / "bin" / "python",
        STACK_ROOT / ".venv" / "bin" / "python",
    ):
        if cand.is_file():
            return str(cand)
    return sys.executable


def get_uds_socket_path() -> Path:
    raw = os.environ.get("SYMON_API_UDS_PATH", "").strip()
    return Path(raw) if raw else DEFAULT_UDS_SOCKET


def get_local_transport() -> str:
    """Return active machine-local transport: `'stdio'` (default), `'uds'`, or `'http'`."""
    env_val = os.environ.get("SYMON_LOCAL_TRANSPORT", "").strip().lower()
    if env_val in VALID_MODES:
        return env_val
    with _LOCK:
        if STATE_PATH.is_file():
            try:
                data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
                mode = str(data.get("local_transport") or "").strip().lower()
                if mode in VALID_MODES:
                    return mode
            except Exception:
                pass
    return "stdio"


def set_local_transport(mode: str, *, updated_by: str = "admin") -> dict[str, Any]:
    clean = str(mode or "").strip().lower()
    if clean not in VALID_MODES:
        raise ValueError(f"Invalid transport {mode!r}; expected one of {VALID_MODES}")
    doc = {
        "schema": "symon/transport/v1",
        "local_transport": clean,
        "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "updated_by": updated_by,
    }
    with _LOCK:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, STATE_PATH)
    return doc


def proxy_check_auth(client: Any, route_slug: str, headers: list[tuple[str, str]]) -> int:
    """Shared auth-check helper used by both stdio and AF_UNIX ASGI proxy clients."""
    try:
        status, _hdrs, _body = client.request_bytes(
            method="GET",
            path="/api/auth/check",
            query_string=f"route={quote(route_slug, safe='/')}",
            headers=headers,
            timeout=8.0,
        )
        return status
    except Exception:
        return 401


def transport_status() -> dict[str, Any]:
    mode = get_local_transport()
    file_doc: dict[str, Any] = {}
    if STATE_PATH.is_file():
        try:
            file_doc = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            file_doc = {}
    uds_path = get_uds_socket_path()
    return {
        "local_transport": mode,
        "valid_modes": list(VALID_MODES),
        "uds_socket": str(uds_path),
        "uds_socket_exists": uds_path.exists(),
        "env_override": os.environ.get("SYMON_LOCAL_TRANSPORT", "").strip().lower() or None,
        "router_boundary": "HTTP/HTTPS (Caddy *:443/*:80)",
        "local_policy": "stdio/uds hybrid (HTTP only crosses router boundary unless admin switch = http; C++/CUDA & MCP remain stdio)",
        "updated_utc": file_doc.get("updated_utc"),
        "updated_by": file_doc.get("updated_by"),
    }


def tcp_listening(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
