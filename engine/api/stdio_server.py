#!/usr/bin/env python3
"""
engine/api/stdio_server.py — Pure stdin/stdout ASGI Runner for SyMoNeuRaL Engine API.
=====================================================================================
Executes the FastAPI application (`engine/api/app.py`) directly over NDJSON stdin/stdout
pipes with ZERO TCP listeners and ZERO HTTP sockets, while preserving full async SSE
streaming, cookies, binary file responses, and headers.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any

# Isolate protocol stdout FD 1 cleanly before FastAPI / PyTorch / hooks import anything
_PROTO_FD = os.dup(1)
_PROTO_OUT = os.fdopen(_PROTO_FD, "w", encoding="utf-8", buffering=1)
os.dup2(2, 1)

_API_DIR = str(Path(__file__).resolve().parent)
_STACK_ROOT = str(Path(__file__).resolve().parents[2])
for _p in (_STACK_ROOT, _API_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app import app  # noqa: E402


class _StdioAsgiBridge:
    def __init__(self) -> None:
        self._write_lock = threading.Lock()
        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(target=self._run_loop, name="symon-api-stdio-loop", daemon=True)
        self._loop_thread.start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def emit(self, obj: dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with self._write_lock:
            _PROTO_OUT.write(line)
            _PROTO_OUT.flush()

    async def _handle_asgi(self, req: dict[str, Any]) -> None:
        req_id = str(req.get("id") or "")
        body_b64 = req.get("body_b64") or ""
        body_bytes = base64.b64decode(body_b64) if body_b64 else b""

        raw_headers: list[tuple[bytes, bytes]] = []
        for item in (req.get("headers") or []):
            if isinstance(item, (list, tuple)) and len(item) == 2:
                raw_headers.append((str(item[0]).lower().encode("latin-1"), str(item[1]).encode("latin-1")))

        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": str(req.get("method") or "GET").upper(),
            "scheme": str(req.get("scheme") or "http"),
            "path": str(req.get("path") or "/"),
            "raw_path": str(req.get("raw_path") or req.get("path") or "/").encode("latin-1"),
            "query_string": str(req.get("query_string") or "").encode("latin-1"),
            "root_path": "",
            "headers": raw_headers,
            "client": tuple(req.get("client") or ("127.0.0.1", 0)),
            "server": ("symon-stdio", 0),
        }

        body_sent = False

        async def receive() -> dict[str, Any]:
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": body_bytes, "more_body": False}
            return {"type": "http.disconnect"}

        started = False
        ended = False

        async def send(message: dict[str, Any]) -> None:
            nonlocal started, ended
            mtype = message.get("type")
            if mtype == "http.response.start":
                started = True
                hdrs_out = [
                    [k.decode("latin-1"), v.decode("latin-1")]
                    for k, v in (message.get("headers") or [])
                ]
                self.emit({
                    "id": req_id,
                    "event": "start",
                    "status": int(message.get("status") or 200),
                    "headers": hdrs_out,
                })
            elif mtype == "http.response.body":
                chunk = message.get("body") or b""
                more = bool(message.get("more_body", False))
                if chunk:
                    self.emit({
                        "id": req_id,
                        "event": "chunk",
                        "data_b64": base64.b64encode(chunk).decode("ascii"),
                    })
                if not more and not ended:
                    ended = True
                    self.emit({"id": req_id, "event": "end"})

        try:
            await app(scope, receive, send)
            if started and not ended:
                self.emit({"id": req_id, "event": "end"})
        except Exception as exc:
            if not started:
                self.emit({
                    "id": req_id,
                    "event": "start",
                    "status": 500,
                    "headers": [["content-type", "application/json"]],
                })
            err_payload = json.dumps({"detail": f"stdio ASGI error: {exc}"}).encode("utf-8")
            self.emit({"id": req_id, "event": "chunk", "data_b64": base64.b64encode(err_payload).decode("ascii")})
            if not ended:
                self.emit({"id": req_id, "event": "end"})

    def dispatch(self, req: dict[str, Any]) -> None:
        asyncio.run_coroutine_threadsafe(self._handle_asgi(req), self._loop)

    def stop(self) -> None:
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._loop_thread.join(timeout=3.0)


def main() -> None:
    bridge = _StdioAsgiBridge()
    bridge.emit({"event": "ready", "status": "ok", "transport": "stdio", "service": "engine/api"})
    try:
        for raw_line in sys.stdin:
            ln = raw_line.strip()
            if not ln:
                continue
            try:
                req = json.loads(ln)
            except json.JSONDecodeError as exc:
                bridge.emit({"event": "error", "error": f"bad json: {exc}"})
                continue
            if req.get("op") == "shutdown":
                bridge.emit({"id": str(req.get("id") or ""), "event": "shutdown", "status": 200})
                break
            bridge.dispatch(req)
    finally:
        bridge.stop()


if __name__ == "__main__":
    main()
