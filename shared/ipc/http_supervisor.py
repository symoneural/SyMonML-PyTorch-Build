"""On-demand local HTTP daemon supervisor used only when runtime transport is switched to `http`."""
from __future__ import annotations

import http.client
import os
import subprocess
import threading
import time

from .transport_state import STACK_ROOT, resolve_symon_python, tcp_listening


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
            if self._api_port and tcp_listening("127.0.0.1", self._api_port):
                return f"http://127.0.0.1:{self._api_port}"
            target_port = 9101 if tcp_listening("127.0.0.1", 9100) else 9100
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
                while time.monotonic() < deadline and not tcp_listening("127.0.0.1", target_port):
                    time.sleep(0.2)
            self._api_port = target_port
            return f"http://127.0.0.1:{target_port}"

    def ensure_mcp_http_url(self, default: str = "http://127.0.0.1:9300") -> str:
        with self._lock:
            if tcp_listening("127.0.0.1", 9300):
                return "http://127.0.0.1:9300"
            py = resolve_symon_python()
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
                while time.monotonic() < deadline and not tcp_listening("127.0.0.1", 9300):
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


_HTTP_SUP = LocalHttpSwitchSupervisor()


def get_http_supervisor() -> LocalHttpSwitchSupervisor:
    return _HTTP_SUP
