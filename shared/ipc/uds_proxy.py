"""Unix Domain Socket (`0600`) HTTP/1.1 client and Uvicorn worker supervisor."""
from __future__ import annotations

import http.client
import os
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

from .transport_state import STACK_ROOT, get_uds_socket_path, resolve_symon_python


class _UnixHttpConnection:
    """Minimal stdlib HTTP/1.1 connection over AF_UNIX domain socket."""

    def __new__(cls, socket_path: Path, timeout: float = 300.0):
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
    """Unix Domain Socket HTTP/1.1 ASGI client + Uvicorn supervisor (`0600`, zero TCP ports)."""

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
                self._proc = subprocess.Popen(
                    [
                        resolve_symon_python(),
                        "-m",
                        "uvicorn",
                        "engine.api.app:app",
                        "--uds",
                        str(sock_path),
                        "--workers",
                        "1",
                        "--log-level",
                        "warning",
                        "--no-access-log",
                    ],
                    cwd=str(STACK_ROOT),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                )
                self._owned_socket = True
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    if self._proc.poll() is not None:
                        rc = self._proc.returncode
                        self.close()
                        raise RuntimeError(f"engine/api uvicorn --uds exited early ({rc})")
                    if _uds_listening(sock_path, timeout=0.25):
                        try:
                            os.chmod(sock_path, 0o600)
                        except OSError:
                            pass
                        return
                    time.sleep(0.12)
                self.close()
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


def get_api_uds_bridge() -> UdsAsgiProxyClient:
    return _API_UDS
