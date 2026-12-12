"""Pure JSON-RPC 2.0 stdio client for local MCP servers (symon-mcp, symon-weather, symon-trade)."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[3]
SYMON_MCP_STDIO = STACK_ROOT / "bridges" / "mcp-outputs" / "symon-mcp" / "stdio_server.py"


class StdioMcpClient:
    """Thread-safe persistent JSON-RPC 2.0 MCP client over stdin/stdout pipes."""

    def __init__(self, script_path: Path | None = None, python_exe: str | None = None) -> None:
        self.script_path = Path(script_path or SYMON_MCP_STDIO)
        self.python_exe = python_exe or sys.executable
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._pending: dict[str, queue.Queue[dict[str, Any] | None]] = {}
        self._initialized = False

    def _ensure_started(self, timeout: float = 5.0) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._initialized:
                return
            self.close()
            if not self.script_path.is_file():
                raise RuntimeError(f"MCP stdio script missing: {self.script_path}")

            env = dict(os.environ)
            env.setdefault("PYTHONUNBUFFERED", "1")
            proc = subprocess.Popen(
                [self.python_exe, str(self.script_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
            )
            assert proc.stdout is not None and proc.stdin is not None
            self._proc = proc

            def _reader() -> None:
                try:
                    for raw in proc.stdout:  # type: ignore[union-attr]
                        ln = raw.strip()
                        if not ln:
                            continue
                        try:
                            msg = json.loads(ln)
                        except json.JSONDecodeError:
                            continue
                        rid = str(msg.get("id") or "")
                        q = self._pending.get(rid)
                        if q is not None:
                            q.put(msg)
                finally:
                    for q in list(self._pending.values()):
                        q.put(None)

            threading.Thread(target=_reader, name="symon-mcp-stdio-reader", daemon=True).start()
            res = self._rpc("initialize", {}, timeout=timeout)
            if "error" in res:
                raise RuntimeError(f"MCP initialize failed: {res['error']}")
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            self._initialized = True

    def _send(self, obj: dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        with self._write_lock:
            self._proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()

    def _rpc(self, method: str, params: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
        req_id = uuid.uuid4().hex[:12]
        q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=1)
        self._pending[req_id] = q
        try:
            self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}})
            msg = q.get(timeout=timeout)
            if msg is None:
                raise RuntimeError("MCP stdio pipe closed")
            return msg
        finally:
            self._pending.pop(req_id, None)

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 10.0) -> dict[str, Any]:
        self._ensure_started(timeout=min(5.0, timeout))
        return self._rpc(method, params, timeout=timeout)

    def list_tools(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        res = self.call("tools/list", {}, timeout=timeout)
        return list(((res.get("result") or {}).get("tools")) or [])

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        return self.call("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._initialized = False
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass


_MCP_CLIENT = StdioMcpClient()


def get_symon_mcp_stdio() -> StdioMcpClient:
    return _MCP_CLIENT
