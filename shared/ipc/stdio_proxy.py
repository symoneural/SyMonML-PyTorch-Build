"""Persistent thread-safe stdin/stdout pipe bridges for local ASGI and MCP processes."""
from __future__ import annotations

import base64
import json
import os
import queue
import subprocess
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .transport_state import API_STDIO_SCRIPT, MCP_STDIO_SCRIPT, STACK_ROOT, proxy_check_auth, resolve_symon_python


class StdioAsgiProxyClient:
    """Thread-safe persistent NDJSON ASGI client over stdin/stdout pipes."""

    def __init__(self, script_path: Path = API_STDIO_SCRIPT, python_exe: str | None = None) -> None:
        self.script_path = Path(script_path)
        self.python_exe = python_exe
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._pending: dict[str, queue.Queue[dict[str, Any] | None]] = {}
        self._ready = False
        self._last_err = ""

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def ensure_started(self, timeout: float = 15.0) -> None:
        with self._lock:
            if self.is_running() and self._ready:
                return
            self.close()
            if not self.script_path.is_file():
                raise RuntimeError(f"engine/api stdio_server.py missing: {self.script_path}")

            env = dict(os.environ)
            env.setdefault("PYTHONUNBUFFERED", "1")
            env["SYMON_LOCAL_TRANSPORT"] = "stdio"

            ready_q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
            proc = subprocess.Popen(
                [self.python_exe or resolve_symon_python(), "-u", str(self.script_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                cwd=str(STACK_ROOT / "engine" / "api"),
                env=env,
            )
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            self._proc = proc

            def _drain_err() -> None:
                try:
                    for ln in proc.stderr:  # type: ignore[union-attr]
                        s = ln.rstrip()
                        if s:
                            self._last_err = s
                except Exception:
                    pass

            def _read_out() -> None:
                try:
                    for raw in proc.stdout:  # type: ignore[union-attr]
                        ln = raw.strip()
                        if not ln:
                            continue
                        try:
                            msg = json.loads(ln)
                        except json.JSONDecodeError:
                            continue
                        if msg.get("event") == "ready":
                            try:
                                ready_q.put_nowait(msg)
                            except queue.Full:
                                pass
                            continue
                        rid = str(msg.get("id") or "")
                        q = self._pending.get(rid)
                        if q is not None:
                            q.put(msg)
                finally:
                    for q in list(self._pending.values()):
                        q.put(None)

            threading.Thread(target=_drain_err, name="shared-api-stdio-err", daemon=True).start()
            threading.Thread(target=_read_out, name="shared-api-stdio-out", daemon=True).start()

            try:
                ready_msg = ready_q.get(timeout=timeout)
                if ready_msg.get("event") != "ready":
                    raise RuntimeError(f"Unexpected ready payload: {ready_msg}")
                self._ready = True
            except queue.Empty as exc:
                self.close()
                raise RuntimeError(f"engine/api stdio_server startup timeout: {self._last_err}") from exc

    def _send(self, payload: dict[str, Any]) -> None:
        if not self.is_running() or self._proc is None or self._proc.stdin is None:
            raise RuntimeError("engine/api stdio process is not running")
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            self._proc.stdin.write(line)
            self._proc.stdin.flush()

    def request_stream(
        self,
        *,
        method: str,
        path: str,
        query_string: str,
        headers: list[tuple[str, str]],
        body: bytes | None,
        client_ip: str = "127.0.0.1",
        timeout: float = 300.0,
    ) -> tuple[int, list[tuple[str, str]], Iterator[bytes]]:
        self.ensure_started()
        req_id = uuid.uuid4().hex[:16]
        q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._pending[req_id] = q
        try:
            self._send(
                {
                    "id": req_id,
                    "method": method.upper(),
                    "path": path,
                    "raw_path": path,
                    "query_string": query_string.lstrip("?"),
                    "headers": [[k, v] for k, v in headers],
                    "body_b64": base64.b64encode(body).decode("ascii") if body else "",
                    "client": [client_ip, 0],
                }
            )
            first = q.get(timeout=timeout)
            if first is None or first.get("event") != "start":
                raise RuntimeError(f"engine/api stdio stream failed before headers: {first}")
            status = int(first.get("status") or 500)
            hdrs_out = [(str(k), str(v)) for k, v in (first.get("headers") or [])]
        except Exception:
            self._pending.pop(req_id, None)
            raise

        def _iter_chunks() -> Iterator[bytes]:
            try:
                while True:
                    ev = q.get(timeout=timeout)
                    if ev is None:
                        break
                    etype = ev.get("event")
                    if etype == "chunk":
                        b64 = ev.get("data_b64") or ""
                        if b64:
                            yield base64.b64decode(b64)
                    elif etype == "end":
                        break
            finally:
                self._pending.pop(req_id, None)

        return status, hdrs_out, _iter_chunks()

    def request_bytes(
        self,
        *,
        method: str,
        path: str,
        query_string: str = "",
        headers: list[tuple[str, str]] | None = None,
        body: bytes | None = None,
        client_ip: str = "127.0.0.1",
        timeout: float = 30.0,
    ) -> tuple[int, list[tuple[str, str]], bytes]:
        status, hdrs, it = self.request_stream(
            method=method,
            path=path,
            query_string=query_string,
            headers=headers or [],
            body=body,
            client_ip=client_ip,
            timeout=timeout,
        )
        return status, hdrs, b"".join(it)

    def check_auth(self, route_slug: str, headers: list[tuple[str, str]]) -> int:
        return proxy_check_auth(self, route_slug, headers)

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._ready = False
            if proc is not None:
                for fh in (proc.stdin, proc.stdout, proc.stderr):
                    if fh is not None:
                        try:
                            fh.close()
                        except Exception:
                            pass
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass


class StdioMcpProxyClient:
    """Thread-safe persistent JSON-RPC 2.0 client to `bridges/mcp-outputs/symon-mcp/stdio_server.py`."""

    def __init__(self, script_path: Path = MCP_STDIO_SCRIPT, python_exe: str | None = None) -> None:
        self.script_path = Path(script_path)
        self.python_exe = python_exe
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._pending: dict[str, queue.Queue[dict[str, Any] | None]] = {}
        self._initialized = False
        self._last_err = ""

    def ensure_started(self, timeout: float = 10.0) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._initialized:
                return
            self.close()
            if not self.script_path.is_file():
                raise RuntimeError(f"MCP stdio_server.py missing: {self.script_path}")

            env = dict(os.environ)
            env.setdefault("PYTHONUNBUFFERED", "1")
            env["SYMON_LOCAL_TRANSPORT"] = "stdio"
            proc = subprocess.Popen(
                [self.python_exe or resolve_symon_python(), "-u", str(self.script_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                cwd=str(self.script_path.parent),
                env=env,
            )
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            self._proc = proc

            def _drain_err() -> None:
                try:
                    for ln in proc.stderr:  # type: ignore[union-attr]
                        s = ln.rstrip()
                        if s:
                            self._last_err = s
                except Exception:
                    pass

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

            threading.Thread(target=_drain_err, name="shared-mcp-stdio-err", daemon=True).start()
            threading.Thread(target=_reader, name="shared-mcp-stdio-reader", daemon=True).start()
            try:
                init_res = self._rpc("initialize", {}, timeout=timeout)
                if "error" in init_res:
                    raise RuntimeError(f"MCP initialize failed: {init_res['error']}")
                self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
                self._initialized = True
            except Exception as exc:
                self.close()
                if isinstance(exc, queue.Empty):
                    raise RuntimeError(f"MCP stdio_server startup timeout: {self._last_err}") from exc
                raise

    def _send(self, obj: dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        with self._write_lock:
            self._proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()

    def _rpc(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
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
        self.ensure_started(timeout=min(5.0, timeout))
        return self._rpc(method, params, timeout=timeout)

    def list_tools(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        res = self.call("tools/list", {}, timeout=timeout)
        return list(((res.get("result") or {}).get("tools")) or [])

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        return self.call("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)

    def handle_http_surface(self, target_path: str, method: str, body: bytes | None) -> tuple[int, dict[str, Any]]:
        self.ensure_started()
        if method == "GET" and target_path == "/health":
            init_res = self._rpc("initialize", {}, timeout=5.0).get("result") or {}
            tools_res = self._rpc("tools/list", {}, timeout=5.0).get("result") or {}
            return 200, {
                "status": "ok",
                "service": "bridges/mcp-outputs/symon-mcp",
                "server": init_res.get("serverInfo") or {"name": "symon-mcp"},
                "transport": "stdio",
                "tool_count": len(tools_res.get("tools") or []),
            }
        if method == "GET" and target_path == "/mcp/tools":
            init_res = self._rpc("initialize", {}, timeout=5.0).get("result") or {}
            tools_res = self._rpc("tools/list", {}, timeout=5.0).get("result") or {}
            return 200, {
                "server": init_res.get("serverInfo") or {"name": "symon-mcp"},
                "transport": "stdio",
                "tools": tools_res.get("tools") or [],
            }
        if method == "POST" and target_path in ("/mcp", "/mcp/"):
            req_obj = json.loads((body or b"{}").decode("utf-8"))
            rpc_method = str(req_obj.get("method") or "")
            params = req_obj.get("params") if isinstance(req_obj.get("params"), dict) else {}
            res = self._rpc(rpc_method, params, timeout=60.0)
            if "id" in req_obj:
                res = {**res, "id": req_obj["id"]}
            return 200, res
        return 404, {"error": f"Unknown MCP path: {target_path}"}

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._initialized = False
            if proc is not None:
                for fh in (proc.stdin, proc.stdout, proc.stderr):
                    if fh is not None:
                        try:
                            fh.close()
                        except Exception:
                            pass
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass


_API_STDIO = StdioAsgiProxyClient()
_MCP_STDIO = StdioMcpProxyClient()


def get_api_stdio_bridge() -> StdioAsgiProxyClient:
    return _API_STDIO


def get_mcp_stdio_bridge() -> StdioMcpProxyClient:
    return _MCP_STDIO
