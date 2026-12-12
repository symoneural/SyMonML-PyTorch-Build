"""
portal/stdio_bridge.py — Pure stdin/stdout Pipe Bridges for Portal (:8000 -> Local APIs)
======================================================================================
When local transport is ``stdio`` (default — zero machine-local TCP listeners),
Flask/Waitress communicates with ``engine/api/stdio_server.py`` (NDJSON ASGI)
and ``bridges/mcp-outputs/symon-mcp/stdio_server.py`` (JSON-RPC 2.0) solely
over OS pipes (fd 0/1).

When the operator toggles the runtime ``stdio <-> http`` switch to ``http`` (or
when ``PORTAL_API_UPSTREAM`` / ``PORTAL_MCP_UPSTREAM`` are explicitly overridden,
e.g. inside unit tests with mock HTTP servers), callers transparently route
over TCP HTTP and can spin up/tear down local HTTP workers cleanly.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

PORTAL_DIR = Path(__file__).resolve().parent
STACK_ROOT = PORTAL_DIR.parent
API_STDIO_SCRIPT = STACK_ROOT / "engine" / "api" / "stdio_server.py"
MCP_STDIO_SCRIPT = STACK_ROOT / "bridges" / "mcp-outputs" / "symon-mcp" / "stdio_server.py"
TRANSPORT_STATE_FILE = STACK_ROOT / "engine" / "api" / "data" / "local_transport.json"
DEFAULT_UDS_SOCKET = STACK_ROOT / "engine" / "api" / "data" / "symon-api.sock"
VALID_MODES = ("stdio", "uds", "http")


def _resolve_python() -> str:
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
    env_val = os.environ.get("SYMON_LOCAL_TRANSPORT", "").strip().lower()
    if env_val in VALID_MODES:
        return env_val
    if TRANSPORT_STATE_FILE.is_file():
        try:
            doc = json.loads(TRANSPORT_STATE_FILE.read_text(encoding="utf-8"))
            mode = str(doc.get("local_transport") or "").strip().lower()
            if mode in VALID_MODES:
                return mode
        except Exception:
            pass
    return "stdio"


def _tcp_listening(host: str, port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class StdioAsgiProxyClient:
    """Thread-safe persistent NDJSON ASGI client over stdin/stdout pipes."""

    def __init__(self, script_path: Path = API_STDIO_SCRIPT) -> None:
        self.script_path = Path(script_path)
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
                [_resolve_python(), "-u", str(self.script_path)],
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

            threading.Thread(target=_drain_err, name="portal-api-stdio-err", daemon=True).start()
            threading.Thread(target=_read_out, name="portal-api-stdio-out", daemon=True).start()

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
        try:
            status, _hdrs, _body = self.request_bytes(
                method="GET",
                path="/api/auth/check",
                query_string=f"route={quote(route_slug, safe='/')}",
                headers=headers,
                timeout=8.0,
            )
            return status
        except Exception:
            return 401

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
    """Thread-safe persistent JSON-RPC 2.0 client to bridges/mcp-outputs/symon-mcp/stdio_server.py."""

    def __init__(self, script_path: Path = MCP_STDIO_SCRIPT) -> None:
        self.script_path = Path(script_path)
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._pending: dict[str, queue.Queue[dict[str, Any] | None]] = {}
        self._initialized = False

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
                [_resolve_python(), "-u", str(self.script_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                cwd=str(self.script_path.parent),
                env=env,
            )
            assert proc.stdin is not None and proc.stdout is not None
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

            threading.Thread(target=_reader, name="portal-mcp-stdio-reader", daemon=True).start()
            init_res = self._rpc("initialize", {}, timeout=timeout)
            if "error" in init_res:
                raise RuntimeError(f"MCP initialize failed: {init_res['error']}")
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            self._initialized = True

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


class LocalHttpSwitchSupervisor:
    """Starts/stops local HTTP daemons only when Admin switches transport to 'http'."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._api_proc: subprocess.Popen[bytes] | None = None
        self._mcp_proc: subprocess.Popen[bytes] | None = None
        self._api_port: int | None = None

    @staticmethod
    def _is_full_api_http(host: str, port: int) -> bool:
        try:
            import http.client

            conn = http.client.HTTPConnection(host, port, timeout=0.6)
            conn.request("GET", "/openapi.json")
            resp = conn.getresponse()
            resp.read()
            conn.close()
            return resp.status == 200
        except Exception:
            return False

    def ensure_api_http_url(self, default: str = "http://127.0.0.1:9100") -> str:
        with self._lock:
            if self._is_full_api_http("127.0.0.1", 9100):
                self._api_port = 9100
                return "http://127.0.0.1:9100"
            if self._api_port and _tcp_listening("127.0.0.1", self._api_port):
                return f"http://127.0.0.1:{self._api_port}"
            target_port = 9101 if _tcp_listening("127.0.0.1", 9100) else 9100
            if self._api_proc is None or self._api_proc.poll() is not None:
                env = dict(os.environ)
                env["SYMON_LOCAL_TRANSPORT"] = "http"
                env["API_HOST"] = "127.0.0.1"
                env["API_PORT"] = str(target_port)
                self._api_proc = subprocess.Popen(
                    ["bash", str(STACK_ROOT / "engine" / "api" / "run_api.sh")],
                    cwd=str(STACK_ROOT / "engine" / "api"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                deadline = time.monotonic() + 14.0
                while time.monotonic() < deadline and not _tcp_listening("127.0.0.1", target_port):
                    time.sleep(0.2)
            self._api_port = target_port
            return f"http://127.0.0.1:{target_port}"

    def ensure_mcp_http_url(self, default: str = "http://127.0.0.1:9300") -> str:
        with self._lock:
            if _tcp_listening("127.0.0.1", 9300):
                return "http://127.0.0.1:9300"
            py = _resolve_python()
            if self._mcp_proc is None or self._mcp_proc.poll() is not None:
                env = dict(os.environ)
                env["SYMON_LOCAL_TRANSPORT"] = "http"
                env["MCP_HOST"] = "127.0.0.1"
                env["MCP_PORT"] = "9300"
                self._mcp_proc = subprocess.Popen(
                    [py, "-u", str(STACK_ROOT / "bridges" / "mcp-outputs" / "symon-mcp" / "http_server.py")],
                    cwd=str(STACK_ROOT / "bridges" / "mcp-outputs" / "symon-mcp"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline and not _tcp_listening("127.0.0.1", 9300):
                    time.sleep(0.15)
            return default

    def ensure_http_workers(self) -> None:
        self.ensure_api_http_url()
        self.ensure_mcp_http_url()

    def stop_http_workers(self) -> None:
        with self._lock:
            self._api_port = None
            for attr in ("_api_proc", "_mcp_proc"):
                proc = getattr(self, attr)
                setattr(self, attr, None)
                if proc is not None:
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
_HTTP_SUP = LocalHttpSwitchSupervisor()


class _UnixHttpConnection:
    """Minimal stdlib HTTP/1.1 connection over AF_UNIX domain socket."""

    def __new__(cls, socket_path: Path, timeout: float = 300.0):
        import http.client

        class _Conn(http.client.HTTPConnection):
            def __init__(self) -> None:
                super().__init__("localhost", timeout=timeout)
                self._socket_path = str(socket_path)

            def connect(self) -> None:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(self.timeout)
                sock.connect(self._socket_path)
                self.sock = sock

        return _Conn()


def _uds_listening(socket_path: Path, timeout: float = 0.25) -> bool:
    if not socket_path.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(socket_path))
            return True
    except OSError:
        return False


class UdsAsgiProxyClient:
    """Unix Domain Socket HTTP/1.1 ASGI client + Uvicorn supervisor (0600, zero TCP ports).

    Keeps engine/api on raw binary AF_UNIX HTTP/1.1 keep-alive/streaming while
    native C++/CUDA inference (symon-stdio) and MCP bridges remain on pure stdio.
    """

    def __init__(self, socket_path: Path | None = None) -> None:
        self._explicit_socket = socket_path
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._owned_socket = False

    @property
    def socket_path(self) -> Path:
        return self._explicit_socket if self._explicit_socket is not None else get_uds_socket_path()

    def is_running(self) -> bool:
        return (self._proc is not None and self._proc.poll() is None) or _uds_listening(self.socket_path)

    def ensure_started(self, timeout: float = 15.0) -> None:
        sock_path = self.socket_path
        if _uds_listening(sock_path):
            return
        with self._lock:
            if _uds_listening(sock_path):
                return
            if self._proc is not None and self._proc.poll() is not None:
                self._proc = None
            if self._proc is None:
                sock_path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    if sock_path.exists():
                        sock_path.unlink()
                except OSError:
                    pass
                env = dict(os.environ)
                env.setdefault("PYTHONUNBUFFERED", "1")
                env["SYMON_LOCAL_TRANSPORT"] = "uds"
                env["SYMON_API_UDS_PATH"] = str(sock_path)
                py = _resolve_python()
                self._proc = subprocess.Popen(
                    [
                        py,
                        "-m",
                        "uvicorn",
                        "app:app",
                        "--uds",
                        str(sock_path),
                        "--workers",
                        "1",
                        "--log-level",
                        "warning",
                        "--no-access-log",
                    ],
                    cwd=str(STACK_ROOT / "engine" / "api"),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                self._owned_socket = True
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    if self._proc.poll() is not None:
                        raise RuntimeError(f"engine/api uvicorn --uds exited early ({self._proc.returncode})")
                    if _uds_listening(sock_path, timeout=0.25):
                        try:
                            os.chmod(sock_path, 0o600)
                        except OSError:
                            pass
                        return
                    time.sleep(0.12)
                raise RuntimeError(f"engine/api UDS startup timeout waiting for {sock_path}")

    def request_stream(
        self,
        *,
        method: str,
        path: str,
        query_string: str = "",
        headers: list[tuple[str, str]] | None = None,
        body: bytes | None = None,
        client_ip: str = "127.0.0.1",
        timeout: float = 300.0,
    ) -> tuple[int, list[tuple[str, str]], Iterator[bytes]]:
        self.ensure_started()
        target = f"{path}?{query_string.lstrip('?')}" if query_string else path
        fwd_hdrs: dict[str, str] = {}
        has_xff = False
        for k, v in (headers or []):
            kl = k.lower()
            if kl in ("host", "content-length", "connection"):
                continue
            if kl == "x-forwarded-for":
                has_xff = True
            fwd_hdrs[k] = v
        if not has_xff and client_ip:
            fwd_hdrs["X-Forwarded-For"] = client_ip
        conn = _UnixHttpConnection(self.socket_path, timeout=timeout)
        try:
            conn.request(method.upper(), target, body=body, headers=fwd_hdrs)
            resp = conn.getresponse()
        except Exception:
            conn.close()
            raise
        raw_hdrs = [(str(k), str(v)) for k, v in resp.getheaders()]

        def _iter_chunks() -> Iterator[bytes]:
            try:
                while True:
                    chunk = resp.read1(512) if hasattr(resp, "read1") else resp.read(512)
                    if not chunk:
                        break
                    yield chunk
            finally:
                conn.close()

        return int(resp.status), raw_hdrs, _iter_chunks()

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
            headers=headers,
            body=body,
            client_ip=client_ip,
            timeout=timeout,
        )
        return status, hdrs, b"".join(it)

    def check_auth(self, route_slug: str, headers: list[tuple[str, str]]) -> int:
        try:
            status, _hdrs, _body = self.request_bytes(
                method="GET",
                path="/api/auth/check",
                query_string=f"route={quote(route_slug, safe='/')}",
                headers=headers,
                timeout=8.0,
            )
            return status
        except Exception:
            return 401

    def close(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            owned = self._owned_socket
            self._owned_socket = False
            sock_path = self.socket_path
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=4.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            if owned:
                try:
                    if sock_path.exists():
                        sock_path.unlink()
                except OSError:
                    pass


_API_UDS = UdsAsgiProxyClient()


def get_api_stdio_bridge() -> StdioAsgiProxyClient:
    return _API_STDIO


def get_api_uds_bridge() -> UdsAsgiProxyClient:
    return _API_UDS


def get_mcp_stdio_bridge() -> StdioMcpProxyClient:
    return _MCP_STDIO


def get_http_supervisor() -> LocalHttpSwitchSupervisor:
    return _HTTP_SUP
