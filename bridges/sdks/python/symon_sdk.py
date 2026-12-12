"""
bridges/sdks/python/symon_sdk.py — First-Party Python SDK (stdio default + http switch).
========================================================================================
Supports switching seamlessly between machine-local ``stdio`` OS pipes (default) and
``http`` transport (router boundary / benchmark switch) across:
  - Engine API (`engine/api/stdio_server.py` <-> `http://127.0.0.1:8000` or `:9100`)
  - Symon MCP (`bridges/mcp-outputs/symon-mcp/stdio_server.py` <-> `:9300`)
  - Direct C++ 27B (`engine/cpp/build/bin/symon-stdio` <-> `:9200`)
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Iterator

STACK_ROOT = Path(__file__).resolve().parents[3]
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))

from engine.api.hooks.transport_switch import get_local_transport  # noqa: E402
from portal.stdio_bridge import (  # noqa: E402
    StdioAsgiProxyClient,
    StdioMcpProxyClient,
    UdsAsgiProxyClient,
)


class SymonPythonClient:
    """Unified SyMoNeuRaL Python SDK with runtime stdio / uds / http switch."""

    def __init__(
        self,
        *,
        transport: str | None = None,
        api_base_url: str = "http://127.0.0.1:8000",
        mcp_base_url: str = "http://127.0.0.1:9300",
        uds_socket_path: str | Path | None = None,
        bearer_token: str | None = None,
    ) -> None:
        self._transport = (transport or get_local_transport()).strip().lower()
        if self._transport not in ("stdio", "uds", "http"):
            raise ValueError(f"Unsupported transport {transport!r}")
        self.api_base_url = api_base_url.rstrip("/")
        self.mcp_base_url = mcp_base_url.rstrip("/")
        self.uds_socket_path = Path(uds_socket_path) if uds_socket_path else None
        self.bearer_token = bearer_token
        self._api_stdio: StdioAsgiProxyClient | None = None
        self._api_uds: UdsAsgiProxyClient | None = None
        self._mcp_stdio: StdioMcpProxyClient | None = None

    @property
    def transport(self) -> str:
        return self._transport

    def set_transport(self, mode: str) -> str:
        clean = str(mode or "").strip().lower()
        if clean not in ("stdio", "uds", "http"):
            raise ValueError(f"Unsupported transport {mode!r}")
        self._transport = clean
        return self._transport

    def _get_api_stdio(self) -> StdioAsgiProxyClient:
        if self._api_stdio is None:
            self._api_stdio = StdioAsgiProxyClient()
        return self._api_stdio

    def _get_api_uds(self) -> UdsAsgiProxyClient:
        if self._api_uds is None:
            self._api_uds = UdsAsgiProxyClient(socket_path=self.uds_socket_path)
        return self._api_uds

    def _get_mcp_stdio(self) -> StdioMcpProxyClient:
        if self._mcp_stdio is None:
            self._mcp_stdio = StdioMcpProxyClient()
        return self._mcp_stdio

    def _headers(self, has_body: bool = False) -> list[tuple[str, str]]:
        hdrs: list[tuple[str, str]] = [("Accept", "application/json")]
        if has_body:
            hdrs.append(("Content-Type", "application/json"))
        if self.bearer_token:
            hdrs.append(("Authorization", f"Bearer {self.bearer_token}"))
        return hdrs

    def request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float = 30.0,
    ) -> tuple[int, dict[str, Any]]:
        path_only, _, qs = path.partition("?")
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        if self._transport in ("stdio", "uds"):
            bridge = self._get_api_stdio() if self._transport == "stdio" else self._get_api_uds()
            status, _hdrs, raw = bridge.request_bytes(
                method=method,
                path=path_only,
                query_string=qs,
                headers=self._headers(body is not None),
                body=body,
                timeout=timeout,
            )
            return status, json.loads(raw.decode("utf-8"))

        url = f"{self.api_base_url}{path}"
        hdr_dict = dict(self._headers(body is not None))
        req = urllib.request.Request(url, data=body, headers=hdr_dict, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return int(exc.code), json.loads(exc.read().decode("utf-8") or "{}")

    def health(self) -> dict[str, Any]:
        status, data = self.request_json("GET", "/health")
        if status != 200:
            raise RuntimeError(f"health failed HTTP {status}: {data}")
        return data

    def context_profile(self) -> dict[str, Any]:
        status, data = self.request_json("GET", "/api/context/profile")
        if status != 200:
            raise RuntimeError(f"context/profile failed HTTP {status}: {data}")
        return data

    def mcp_tools(self) -> list[dict[str, Any]]:
        if self._transport != "http":
            status, res = self._get_mcp_stdio().handle_http_surface("/mcp/tools", "GET", None)
            if status != 200:
                raise RuntimeError(f"mcp tools error {status}: {res}")
            return list(res.get("tools") or [])
        with urllib.request.urlopen(f"{self.mcp_base_url}/mcp/tools", timeout=5.0) as resp:
            return list((json.loads(resp.read().decode("utf-8"))).get("tools") or [])

    def mcp_call(self, tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        rpc_body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": arguments or {}}}
        if self._transport != "http":
            _st, res = self._get_mcp_stdio().handle_http_surface("/mcp", "POST", json.dumps(rpc_body).encode("utf-8"))
            return res
        req = urllib.request.Request(
            f"{self.mcp_base_url}/mcp",
            data=json.dumps(rpc_body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str = "symon-27b",
        max_tokens: int = 256,
        temperature: float = 0.2,
        reasoning_enabled: bool | None = False,
        reasoning_effort: str = "off",
        timeout: float = 120.0,
    ) -> Iterator[str]:
        payload = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "reasoning_enabled": reasoning_enabled,
            "reasoning_effort": reasoning_effort,
            "stream": True,
        }
        body = json.dumps(payload).encode("utf-8")
        if self._transport in ("stdio", "uds"):
            hdrs = self._headers(True) + [("Accept", "text/event-stream")]
            bridge = self._get_api_stdio() if self._transport == "stdio" else self._get_api_uds()
            status, _rh, it = bridge.request_stream(
                method="POST",
                path="/v1/chat/completions",
                query_string="",
                headers=hdrs,
                body=body,
                timeout=timeout,
            )
            if status >= 400:
                raise RuntimeError(f"stdio chat error {status}: {b''.join(it).decode('utf-8', 'replace')}")
            buf = b""
            for chunk in it:
                buf += chunk
                while b"\n" in buf:
                    line_b, buf = buf.split(b"\n", 1)
                    s = line_b.decode("utf-8", "replace").strip()
                    if s.startswith("data:"):
                        pl = s[5:].strip()
                        if pl == "[DONE]":
                            return
                        try:
                            obj = json.loads(pl)
                            delta = ((obj.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                            if delta:
                                yield delta
                        except json.JSONDecodeError:
                            pass
            return

        req = urllib.request.Request(
            f"{self.api_base_url}/v1/chat/completions",
            data=body,
            headers={**dict(self._headers(True)), "Accept": "text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw_ln in resp:
                s = raw_ln.decode("utf-8", "replace").strip()
                if s.startswith("data:"):
                    pl = s[5:].strip()
                    if pl == "[DONE]":
                        return
                    try:
                        obj = json.loads(pl)
                        delta = ((obj.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                        if delta:
                            yield delta
                    except json.JSONDecodeError:
                        pass

    def close(self) -> None:
        if self._api_stdio is not None:
            self._api_stdio.close()
            self._api_stdio = None
        if self._api_uds is not None:
            self._api_uds.close()
            self._api_uds = None
        if self._mcp_stdio is not None:
            self._mcp_stdio.close()
            self._mcp_stdio = None
