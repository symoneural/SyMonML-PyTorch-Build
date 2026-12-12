"""Runtime switch between machine-local `stdio`, hybrid `uds` (Unix domain socket), and `http` transport."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

STATE_PATH = Path(__file__).resolve().parents[1] / "data" / "local_transport.json"
DEFAULT_UDS_PATH = Path(__file__).resolve().parents[1] / "data" / "symon-api.sock"
VALID_MODES = ("stdio", "uds", "http")
_LOCK = threading.RLock()


def get_uds_socket_path() -> Path:
    raw = os.environ.get("SYMON_API_UDS_PATH", "").strip()
    return Path(raw) if raw else DEFAULT_UDS_PATH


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
