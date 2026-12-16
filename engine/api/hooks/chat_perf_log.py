"""Per-turn chat performance log (privacy-safe): timings, tokens, speed and tool use, never message text.

One JSON line per streamed chat turn in `engine/api/data/chat_perf.jsonl` (mode 0600, rotated at 5 MB to
`.1`). The user is recorded only as a short salted hash. Read it with `scripts/chat_perf_report.py`.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LOG = REPO_ROOT / "engine" / "api" / "data" / "chat_perf.jsonl"
LIVE_DATA_DIR = DEFAULT_LOG.parent.resolve()
SERVICE_UNIT = "symonstack.service"
MAX_BYTES = 5 * 1024 * 1024
_LOCK = threading.Lock()


def _is_test_process() -> bool:
    """True when this process is a test runner (`python -m unittest ...` or pytest).

    Not "unittest is imported": torch imports unittest internally (torch/utils/_config_module.py), and the live
    engine imports torch, so that check would switch perf logging off in production. Test stacks started as
    separate processes (tests/_stub_api_runner.py) are kept out of the live log by the service-cgroup check.
    """
    main_spec = getattr(sys.modules.get("__main__"), "__spec__", None)
    main_name = getattr(main_spec, "name", "") or ""
    return (
        main_name.split(".")[0] in ("unittest", "pytest")
        or "pytest" in sys.modules
        or bool(os.environ.get("PYTEST_CURRENT_TEST"))
    )


def _in_symonstack_service() -> bool:
    """True only when this process actually runs inside the symonstack.service cgroup.

    On desktop systemd Linux (KDE/xrdp/IDE terminals), INVOCATION_ID is inherited by
    interactive shells and test runners from their parent desktop scope/service, so
    checking INVOCATION_ID alone leaks test turns into the live perf log.
    """
    if not os.environ.get("INVOCATION_ID"):
        return False
    try:
        cgroup_text = Path("/proc/self/cgroup").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in cgroup_text.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3:
            cg_path = parts[2].strip()
            if cg_path.endswith(f"/{SERVICE_UNIT}") or f"/{SERVICE_UNIT}/" in cg_path:
                return True
    return False


def _is_under_live_data_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to(LIVE_DATA_DIR)
        return True
    except ValueError:
        return False


def log_path(*, for_reading: bool = False) -> Path | None:
    """Resolve the perf-log path safely.

    - Reading (`for_reading=True`): explicit SYMON_CHAT_PERF_LOG or DEFAULT_LOG.
    - Writing (`for_reading=False`):
      1. Explicit SYMON_CHAT_PERF_LOG wins, except test processes are blocked from
         writing anywhere under `engine/api/data/`.
      2. Otherwise, log to DEFAULT_LOG only inside `symonstack.service` (verified via
         `/proc/self/cgroup` + `INVOCATION_ID`) and never inside a test runner.
    """
    explicit = os.environ.get("SYMON_CHAT_PERF_LOG", "").strip()
    if explicit:
        target = Path(explicit)
        if not for_reading and _is_test_process() and _is_under_live_data_dir(target):
            return None
        return target
    if for_reading:
        return DEFAULT_LOG
    if _is_test_process():
        return None
    if _in_symonstack_service():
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
