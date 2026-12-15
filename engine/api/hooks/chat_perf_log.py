"""Per-turn chat performance log (privacy-safe): timings, tokens, speed and tool use, never message text.

One JSON line per streamed chat turn in `engine/api/data/chat_perf.jsonl` (mode 0600, rotated at 5 MB to
`.1`). The user is recorded only as a short salted hash. Read it with `scripts/chat_perf_report.py`.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LOG = REPO_ROOT / "engine" / "api" / "data" / "chat_perf.jsonl"
MAX_BYTES = 5 * 1024 * 1024
_LOCK = threading.Lock()


def log_path(*, for_reading: bool = False) -> Path | None:
    """Explicit SYMON_CHAT_PERF_LOG wins. Otherwise log only inside the systemd service (INVOCATION_ID),
    so test runs and ad-hoc scripts never write dummy-model turns into the live log."""
    explicit = os.environ.get("SYMON_CHAT_PERF_LOG", "").strip()
    if explicit:
        return Path(explicit)
    if for_reading or os.environ.get("INVOCATION_ID"):
        return DEFAULT_LOG
    return None


def user_tag(user: dict[str, Any] | None) -> str:
    if not user:
        return "admin-bearer"
    salt = os.environ.get("SYMON_PERF_LOG_SALT", "symon-perf")
    return hashlib.sha256(f"{salt}:{user.get('id')}".encode()).hexdigest()[:10]


def mcp_summary(mcp_res: dict[str, Any] | None) -> dict[str, Any]:
    """Tool routing facts from the orchestrator result: which tools, how long, whether they worked."""
    if not mcp_res:
        return {}
    tele = mcp_res.get("telemetry") or {}
    tools = [
        {
            "tool": f"{t.get('connector_id')}::{t.get('tool_name')}",
            "status": t.get("status"),
            "latency_ms": t.get("latency_ms"),
        }
        for t in mcp_res.get("tool_executions") or []
    ]
    return {
        "candidates": tele.get("candidates_count"),
        "invoked": bool(tele.get("mcp_invoked")) or bool(tools),
        "skipped": bool(tele.get("mcp_skipped")),
        "selection_ms": tele.get("selection_ms"),
        "exec_ms": tele.get("exec_ms"),
        "phase1_prompt_tokens": tele.get("phase1_prompt_tokens"),
        "phase1_completion_tokens": tele.get("phase1_completion_tokens"),
        "tools": tools,
        "app_cards": [c.get("app_id") for c in mcp_res.get("app_cards") or [] if isinstance(c, dict)],
    }


def record_turn(entry: dict[str, Any]) -> None:
    """Append one turn. Never raises: logging must not break chat."""
    try:
        path = log_path()
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **entry}, default=str)
        with _LOCK:
            if path.exists() and path.stat().st_size > MAX_BYTES:
                path.replace(path.with_suffix(path.suffix + ".1"))
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass
