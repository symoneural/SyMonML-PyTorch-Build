"""
bridges/mcp-outputs/symon-mcp/hooks/cpp_hook.py — Standalone HTTP Hook to engine/cpp (:9200).
"""

from __future__ import annotations

import os
import urllib.request
from pathlib import Path
from typing import Any


def cpp_base_url() -> str:
    if os.environ.get("CPP_BASE_URL"):
        return os.environ["CPP_BASE_URL"].rstrip("/")
    port_file = Path(__file__).resolve().parents[4] / "engine" / "cpp" / "PORT"
    port = port_file.read_text(encoding="utf-8").strip() if port_file.is_file() else "9200"
    return f"http://127.0.0.1:{port}"


def cpp_health() -> dict[str, Any]:
    url = f"{cpp_base_url()}/health"
    try:
        with urllib.request.urlopen(url, timeout=0.6) as resp:
            return {"up": resp.status == 200, "url": cpp_base_url(), "status_code": resp.status}
    except Exception as exc:
        return {"up": False, "url": cpp_base_url(), "detail": str(exc)}
