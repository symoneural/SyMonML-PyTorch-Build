#!/usr/bin/env python3
"""Local-fixture tests for the Flask /mcp authorization gate and for the MCP
tool registry. No live engine, no live bridge, no systemd, no network.

Covers:
  F1 unauthenticated remote request to /mcp → 401 (and no upstream request made)
  F2 customer-session remote request to /mcp → 403
  F3 admin-session remote request to /mcp → 200 (reaches bridge upstream)
  F4 /mcp on loopback with SYMON_REQUIRE_AUTH=0 → open (dev ergonomics)
  F5 push/pull are NOT in the MCP tool registry
  F6 sync_minio_artifact handler refuses push/pull even if the schema is
     bypassed (defense-in-depth)
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
PORTAL_DIR = REPO_ROOT / "portal"
MCP_DIR = REPO_ROOT / "bridges" / "mcp-outputs" / "symon-mcp"

for p in (str(PORTAL_DIR), str(MCP_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)


class _FakeResponse:
    """Replaces http.client.HTTPResponse for the upstream auth-check calls."""

    def __init__(self, status: int, body: bytes = b"") -> None:
        self.status = status
        self._body = body

    def read(self, *a, **k) -> bytes:
        return self._body

    def read1(self, *a, **k) -> bytes:
        return self._body

    def getheader(self, key: str, default: str = "") -> str:
        return default

    def getheaders(self) -> list[tuple[str, str]]:
        return [("Content-Type", "application/json"), ("Content-Length", str(len(self._body)))]


class _ScriptedConn:
    """Stand-in for http.client.HTTPConnection. Returns scripted responses
    based on the requested path, and records every request for assertions."""

    calls: list[tuple[str, str]] = []

    def __init__(self, host: str, port: int, timeout: float = 5) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._pending: _FakeResponse | None = None

    def request(self, method: str, path: str, body=None, headers=None) -> None:  # noqa: ANN001
        _ScriptedConn.calls.append((method, path))
        # /api/auth/check is scripted per class attribute (default: 401)
        if path.startswith("/api/auth/check"):
            status = getattr(_ScriptedConn, "auth_status", 401)
            self._pending = _FakeResponse(status, b"{}")
        elif path.startswith("/mcp") or path.startswith("/health"):
            self._pending = _FakeResponse(200, b'{"ok":true,"upstream":"fake"}')
        else:
            self._pending = _FakeResponse(200, b'{}')

    def getresponse(self) -> _FakeResponse:
        assert self._pending is not None
        return self._pending

    def close(self) -> None:
        self._pending = None


class McpAuthorizationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import flask_app  # type: ignore
        cls.flask_app = flask_app
        cls.app = flask_app.app
        cls.app.testing = True

    def setUp(self) -> None:
        _ScriptedConn.calls = []
        _ScriptedConn.auth_status = 401
        # Patch http.client conns that _check_upstream_auth and _proxy_upstream
        # build. Both use http.client.HTTPConnection (from `urlsplit` on
        # http://127.0.0.1:...), so a single mock covers both.
        self._http_patch = mock.patch("flask_app.http.client.HTTPConnection", _ScriptedConn)
        self._http_patch.start()

    def tearDown(self) -> None:
        self._http_patch.stop()

    def _client(self):
        return self.app.test_client()

    def _headers_remote_https(self, cookie: str | None = None) -> dict[str, str]:
        """Headers that make the Flask app treat the request as a remote-HTTPS
        caller — the branch that forces the /mcp auth gate."""
        h = {"Host": "symoneural.com", "X-Forwarded-Host": "symoneural.com"}
        if cookie:
            h["Cookie"] = cookie
        return h

    # ---- F1 -----------------------------------------------------------
    def test_1_unauth_remote_mcp_is_401(self) -> None:
        _ScriptedConn.auth_status = 401
        resp = self._client().post("/mcp", data="{}", headers=self._headers_remote_https())
        self.assertEqual(resp.status_code, 401,
                         f"expected 401, got {resp.status_code}: {resp.data!r}")
        # Confirm only the auth-check reached the upstream — no /mcp forward.
        paths = [p for _, p in _ScriptedConn.calls]
        self.assertTrue(any(p.startswith("/api/auth/check") for p in paths))
        self.assertFalse(any(p.startswith("/mcp") for p in paths),
                         "unauth request must NOT be forwarded to the bridge")

    # ---- F2 -----------------------------------------------------------
    def test_2_customer_session_mcp_is_403(self) -> None:
        # Upstream auth-check for /symontraining returns 403 when logged-in
        # customer (admin_only_route). Our gate maps this to 403.
        _ScriptedConn.auth_status = 403
        resp = self._client().post(
            "/mcp",
            data="{}",
            headers=self._headers_remote_https(cookie="symon_session=customer-session-xyz"),
        )
        self.assertEqual(resp.status_code, 403, f"expected 403, got {resp.status_code}")
        paths = [p for _, p in _ScriptedConn.calls]
        self.assertFalse(any(p == "/mcp" for p in paths),
                         "customer request must NOT reach the bridge")

    # ---- F3 -----------------------------------------------------------
    def test_3_admin_session_mcp_reaches_bridge(self) -> None:
        _ScriptedConn.auth_status = 200
        resp = self._client().post(
            "/mcp",
            data='{"jsonrpc":"2.0","method":"tools/list","id":1}',
            headers=self._headers_remote_https(cookie="symon_session=admin-session-xyz"),
        )
        self.assertEqual(resp.status_code, 200, f"expected 200, got {resp.status_code}")
        # auth-check PLUS bridge /mcp POST both happened.
        paths = [p for _, p in _ScriptedConn.calls]
        self.assertTrue(any(p.startswith("/api/auth/check") for p in paths))
        self.assertTrue(any(p == "/mcp" for p in paths),
                        "admin request must forward to the bridge")

    # ---- F4 -----------------------------------------------------------
    def test_4_loopback_with_auth_off_bypasses_gate(self) -> None:
        # No X-Forwarded-Host → _is_remote_host is False; SYMON_REQUIRE_AUTH
        # is not set in this test env → the gate is intentionally skipped
        # to keep dev ergonomics on 127.0.0.1.
        with mock.patch.dict(os.environ, {"SYMON_REQUIRE_AUTH": "0"}, clear=False):
            _ScriptedConn.auth_status = 401  # would 401 if auth were checked
            resp = self._client().post(
                "/mcp",
                data='{"jsonrpc":"2.0","method":"tools/list","id":1}',
                headers={"Host": "127.0.0.1:8000"},
            )
        self.assertEqual(resp.status_code, 200, f"loopback dev path should pass, got {resp.status_code}")
        paths = [p for _, p in _ScriptedConn.calls]
        self.assertFalse(any(p.startswith("/api/auth/check") for p in paths),
                         "loopback path must not auth-check (dev ergonomics)")

    def _import_mcp_tools(self):
        """Load bridges/symon-mcp/tools.py by explicit file path. Using a
        unique module name avoids the collision between the bridge's `tools`
        and `hooks` modules and the engine's same-named packages when both
        are loaded in the same `unittest discover` run."""
        import importlib.util
        src = MCP_DIR / "tools.py"
        spec = importlib.util.spec_from_file_location("mcp_bridge_tools_fixture", src)
        mod = importlib.util.module_from_spec(spec)
        # tools.py does `from hooks import ...` — make MCP_DIR precede any
        # other on-path `hooks` package while loading this one file.
        import sys as _sys
        before = list(_sys.path)
        _sys.path.insert(0, str(MCP_DIR))
        # Force the bridge's own `hooks` package to shadow any engine `hooks`
        # that was cached from an earlier test import.
        shadowed = _sys.modules.pop("hooks", None)
        shadowed_subs = {k: _sys.modules.pop(k) for k in list(_sys.modules) if k.startswith("hooks.")}
        try:
            spec.loader.exec_module(mod)
        finally:
            _sys.path[:] = before
            _sys.modules.pop("hooks", None)
            for k in list(_sys.modules):
                if k.startswith("hooks."):
                    _sys.modules.pop(k, None)
            if shadowed is not None:
                _sys.modules["hooks"] = shadowed
            for k, v in shadowed_subs.items():
                _sys.modules[k] = v
        return mod

    # ---- F5 -----------------------------------------------------------
    def test_5_push_pull_not_in_mcp_tool_registry(self) -> None:
        tools = self._import_mcp_tools()
        sync = next((t for t in tools.TOOL_DEFINITIONS if t["name"] == "sync_minio_artifact"), None)
        self.assertIsNotNone(sync, "sync_minio_artifact must still be registered")
        allowed = sync["inputSchema"]["properties"]["action"]["enum"]
        self.assertEqual(set(allowed), {"verify", "list"},
                         f"MCP action enum must be exactly {{verify,list}}, got {allowed}")
        self.assertNotIn("push", allowed)
        self.assertNotIn("pull", allowed)

    # ---- F6 -----------------------------------------------------------
    def test_6_handler_refuses_push_pull_even_if_schema_is_bypassed(self) -> None:
        tools = self._import_mcp_tools()
        for bad in ("push", "pull", "arbitrary"):
            result = tools.call_tool("sync_minio_artifact", {"action": bad})
            self.assertFalse(result.get("ok", False), f"action={bad!r} must be refused; got {result!r}")
            self.assertIn("MCP", result.get("note", "") + result.get("error", ""),
                          f"result should name MCP in its refusal: {result!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
