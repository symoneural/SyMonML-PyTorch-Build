#!/usr/bin/env python3
"""
tests/test_custom_mcp_oauth.py
==============================
User-added remote MCP servers with OAuth (CIMD + PKCE), verified against a local fake
authorization server + MCP server:
  1. CIMD document is public and self-consistent (client_id == its own URL).
  2. Discovery (RFC 9728 path-specific PRM, RFC 8414 issuer match) and PKCE S256 authorization URL.
  3. Full connect flow through the real API: add (consent required) -> start -> callback -> tools visible.
  4. Callback protections: state is single-use, bound to the starting user, `iss` must match.
  5. Token refresh on expiry and on 401; disconnect revokes tokens.
  6. Read-only policy: write tools are hidden unless the turn is approved; auth-only tools hidden until connected.
  7. Per-user isolation, privacy-mode gating, SSRF / HTTPS guards, and orchestrator integration.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks import custom_mcp_oauth as oauth_mod  # noqa: E402
from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
from engine.api.hooks.custom_mcp_oauth import OAuthError, SafeHttp  # noqa: E402
from engine.api.hooks.custom_mcp_service import CustomMcpError, CustomMcpService  # noqa: E402
from engine.api.hooks.custom_mcp_store import CustomMcpStore  # noqa: E402
from engine.api.hooks.open_mcp_gateway import OpenMcpGateway  # noqa: E402
from engine.api.hooks.open_mcp_orchestrator import run_model_controlled_mcp  # noqa: E402

PUBLIC_BASE = "https://symoneural.test"


def _allow_all(url: str) -> tuple[bool, str]:
    return True, url


class FakeProvider:
    """A fake OAuth authorization server + MCP server, in one loopback HTTP server."""

    TOOLS = [
        {
            "name": "search_markets",
            "description": "Find prediction markets by search terms.",
            "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            "annotations": {"readOnlyHint": True, "title": "Search markets"},
            "_meta": {"securitySchemes": [{"type": "noauth"}]},
        },
        {
            "name": "get_balance",
            "description": "Read your current cash and portfolio balance.",
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True, "title": "Get account balance"},
            "_meta": {"securitySchemes": [{"type": "oauth2", "scopes": ["read::portfolio"]}]},
        },
        {
            "name": "create_price_alert",
            "description": "Create a price alert on a market.",
            "inputSchema": {"type": "object", "properties": {"ticker": {"type": "string"}}},
            "annotations": {"readOnlyHint": False, "destructiveHint": True, "title": "Create price alert"},
            "_meta": {"securitySchemes": [{"type": "oauth2", "scopes": ["write::alerts"]}]},
        },
    ]

    def __init__(self) -> None:
        self.codes: dict[str, dict[str, str]] = {}
        self.valid_access: set[str] = set()
        self.refresh_valid: set[str] = set()
        self.revoked: list[str] = []
        self.token_requests: list[dict[str, str]] = []
        self.expires_in = 3600
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a) -> None:  # noqa: ANN002
                return

            def _json(self, status: int, obj: object, headers: dict[str, str] | None = None) -> None:
                body = json.dumps(obj).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                base = provider.base
                if self.path == "/.well-known/oauth-protected-resource/mcp":
                    return self._json(200, {
                        "resource": f"{base}/mcp",
                        "authorization_servers": [base],
                        "scopes_supported": ["read::portfolio", "write::alerts"],
                    })
                if self.path == "/.well-known/oauth-authorization-server":
                    return self._json(200, {
                        "issuer": base,
                        "authorization_endpoint": f"{base}/authorize",
                        "token_endpoint": f"{base}/token",
                        "revocation_endpoint": f"{base}/revoke",
                        "code_challenge_methods_supported": ["S256"],
                        "client_id_metadata_document_supported": True,
                        "token_endpoint_auth_methods_supported": ["none"],
                        "authorization_response_iss_parameter_supported": True,
                    })
                return self._json(404, {"error": "not_found"})

            def do_POST(self) -> None:  # noqa: N802
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/token":
                    form = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
                    provider.token_requests.append(form)
                    return provider.handle_token(self, form)
                if self.path == "/revoke":
                    form = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode()).items()}
                    provider.revoked.append(form.get("token", ""))
                    return self._json(200, {})
                if self.path == "/mcp":
                    return provider.handle_mcp(self, json.loads(raw.decode() or "{}"))
                return self._json(404, {"error": "not_found"})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # The test plays the user's browser: approve an authorization URL and get a code back.
    def approve(self, authorization_url: str) -> dict[str, str]:
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(authorization_url).query).items()}
        code = secrets.token_urlsafe(16)
        self.codes[code] = q
        return {"code": code, "state": q["state"], "iss": self.base}

    def _issue(self, handler: BaseHTTPRequestHandler) -> None:
        at, rt = f"AT-{secrets.token_hex(4)}", f"RT-{secrets.token_hex(4)}"
        self.valid_access.add(at)
        self.refresh_valid.add(rt)
        handler._json(200, {"access_token": at, "refresh_token": rt, "token_type": "Bearer", "expires_in": self.expires_in})

    def handle_token(self, handler: BaseHTTPRequestHandler, form: dict[str, str]) -> None:
        if form.get("client_id") != f"{PUBLIC_BASE}/api/mcp/oauth/client-metadata.json":
            return handler._json(400, {"error": "invalid_client"})
        if form.get("resource") != f"{self.base}/mcp":
            return handler._json(400, {"error": "invalid_target"})
        if form.get("grant_type") == "authorization_code":
            req = self.codes.pop(form.get("code", ""), None)
            if req is None or form.get("redirect_uri") != req["redirect_uri"]:
                return handler._json(400, {"error": "invalid_grant"})
            digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != req["code_challenge"]:
                return handler._json(400, {"error": "invalid_grant", "error_description": "PKCE mismatch"})
            return self._issue(handler)
        if form.get("grant_type") == "refresh_token":
            if form.get("refresh_token") not in self.refresh_valid:
                return handler._json(400, {"error": "invalid_grant"})
            self.refresh_valid.discard(form["refresh_token"])
            return self._issue(handler)
        return handler._json(400, {"error": "unsupported_grant_type"})

    def handle_mcp(self, handler: BaseHTTPRequestHandler, msg: dict) -> None:
        auth = handler.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        if token and token not in self.valid_access:
            return handler._json(401, {"error": "invalid_token"})
        method = msg.get("method")
        if method == "initialize":
            return handler._json(200, {"jsonrpc": "2.0", "id": msg.get("id"), "result": {
                "protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"},
            }}, {"Mcp-Session-Id": "sess-1"})
        if method == "notifications/initialized":
            handler.send_response(202)
            handler.end_headers()
            return None
        if method == "tools/list":
            return handler._json(200, {"jsonrpc": "2.0", "id": msg.get("id"), "result": {"tools": self.TOOLS}})
        if method == "tools/call":
            name = msg["params"]["name"]
            if name != "search_markets" and not token:
                return handler._json(401, {"error": "unauthorized"})
            text = {"search_markets": "Market FED-CUT yes 41c", "get_balance": "Available cash $10.00"}.get(name, "alert created")
            return handler._json(200, {"jsonrpc": "2.0", "id": msg.get("id"), "result": {"content": [{"type": "text", "text": text}]}})
        return handler._json(200, {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32601, "message": "nope"}})


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-custom-mcp-")
        self.tmp = Path(self._tmp.name)
        self.provider = FakeProvider()
        self.store = CustomMcpStore(self.tmp / "custom_mcp.sqlite3")
        self.svc = CustomMcpService(
            self.store,
            http=SafeHttp(url_guard=_allow_all, require_https=False, timeout=5),
            public_base_url=PUBLIC_BASE,
        )

    def tearDown(self) -> None:
        self.provider.close()
        self._tmp.cleanup()

    def add_provider(self, user_id: int = 1) -> dict:
        return self.svc.add_server(user_id, name="Kalshi", description="", url=f"{self.provider.base}/mcp", consent=True)

    def connect(self, user_id: int, server: dict) -> dict:
        auth_url = self.svc.start_connect(user_id, server["id"])
        cb = self.provider.approve(auth_url)
        return self.svc.finish_connect(user_id, state=cb["state"], code=cb["code"], iss=cb["iss"])


class CustomMcpServiceTests(_Base):
    def test_cimd_document_is_self_consistent(self) -> None:
        doc = oauth_mod.client_metadata_document(PUBLIC_BASE)
        self.assertEqual(doc["client_id"], f"{PUBLIC_BASE}/api/mcp/oauth/client-metadata.json")
        self.assertEqual(doc["redirect_uris"], [f"{PUBLIC_BASE}/api/mcp/oauth/callback"])
        self.assertEqual(doc["token_endpoint_auth_method"], "none")
        self.assertEqual(doc["grant_types"], ["authorization_code", "refresh_token"])

    def test_add_requires_consent_and_discovers_oauth(self) -> None:
        with self.assertRaises(CustomMcpError):
            self.svc.add_server(1, name="X", description="", url=f"{self.provider.base}/mcp", consent=False)
        srv = self.add_provider()
        self.assertEqual(srv["auth_mode"], "oauth")
        self.assertEqual(srv["status"], "needs_sign_in")
        self.assertEqual(srv["scopes"], ["read::portfolio", "write::alerts"])
        self.assertEqual({t["name"] for t in srv["tools"]}, {"search_markets", "get_balance", "create_price_alert"})
        with self.assertRaises(ValueError):
            self.add_provider()  # same URL twice

    def test_authorization_url_uses_pkce_s256_resource_and_cimd_client(self) -> None:
        srv = self.add_provider()
        url = self.svc.start_connect(1, srv["id"])
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
        self.assertEqual(q["code_challenge_method"], "S256")
        self.assertEqual(q["client_id"], f"{PUBLIC_BASE}/api/mcp/oauth/client-metadata.json")
        self.assertEqual(q["resource"], f"{self.provider.base}/mcp")
        self.assertEqual(q["scope"], "read::portfolio write::alerts")
        self.assertGreaterEqual(len(q["state"]), 32)

    def test_full_connect_flow_stores_tokens_and_calls_auth_tool(self) -> None:
        srv = self.connect(1, self.add_provider())
        self.assertEqual(srv["status"], "connected")
        self.assertTrue(srv["connected"])
        res = self.svc.call_tool(1, srv["server_id"], "get_balance", {})
        self.assertTrue(res["ok"])
        self.assertIn("$10.00", res["text"])
        self.assertTrue(res["read_only"])
        self.assertEqual(self.provider.token_requests[0]["grant_type"], "authorization_code")

    def test_state_is_single_use_user_bound_and_iss_checked(self) -> None:
        srv = self.add_provider(user_id=1)
        cb = self.provider.approve(self.svc.start_connect(1, srv["id"]))
        with self.assertRaises(CustomMcpError):  # different SymonStack user finishing the flow
            self.svc.finish_connect(2, state=cb["state"], code=cb["code"], iss=cb["iss"])
        with self.assertRaises(CustomMcpError):  # state was consumed by the failed attempt
            self.svc.finish_connect(1, state=cb["state"], code=cb["code"], iss=cb["iss"])
        cb2 = self.provider.approve(self.svc.start_connect(1, srv["id"]))
        with self.assertRaises(CustomMcpError):  # issuer mismatch (mix-up attack)
            self.svc.finish_connect(1, state=cb2["state"], code=cb2["code"], iss="https://evil.example")
        cb3 = self.provider.approve(self.svc.start_connect(1, srv["id"]))
        with self.assertRaises(CustomMcpError):  # server promises iss, response omits it
            self.svc.finish_connect(1, state=cb3["state"], code=cb3["code"], iss=None)
        self.assertIsNone(self.store.get_tokens(1, srv["id"]))

    def test_refresh_on_expiry_and_on_401(self) -> None:
        refreshes = lambda: [r["grant_type"] for r in self.provider.token_requests].count("refresh_token")  # noqa: E731
        srv = self.connect(1, self.add_provider())
        self.assertEqual(refreshes(), 0)

        # Expiry: a token inside the 60 s margin is refreshed before use.
        self.provider.expires_in = 1
        self.store.save_tokens(1, srv["id"], {**self.store.get_tokens(1, srv["id"]), "expires_in": 1})
        first = self.store.get_tokens(1, srv["id"])["access_token"]
        self.provider.expires_in = 3600
        self.assertTrue(self.svc.call_tool(1, srv["server_id"], "get_balance", {})["ok"])
        second = self.store.get_tokens(1, srv["id"])["access_token"]
        self.assertNotEqual(first, second)
        self.assertEqual(refreshes(), 1)

        # 401: the server revokes the token behind our back; one refresh, then the call succeeds.
        self.provider.valid_access.discard(second)
        self.svc._sessions.clear()
        self.assertTrue(self.svc.call_tool(1, srv["server_id"], "get_balance", {})["ok"])
        self.assertNotEqual(self.store.get_tokens(1, srv["id"])["access_token"], second)
        self.assertEqual(refreshes(), 2)

    def test_failed_refresh_clears_tokens_and_asks_to_reconnect(self) -> None:
        self.provider.expires_in = 1
        srv = self.connect(1, self.add_provider())
        self.provider.refresh_valid.clear()
        res = self.svc.call_tools(1, [{"server_id": srv["server_id"], "tool_name": "get_balance", "arguments": {}}])
        self.assertFalse(res[0]["ok"])
        self.assertIsNone(self.store.get_tokens(1, srv["id"]))
        self.assertEqual(self.svc.list_servers(1)[0]["status"], "error")
        self.assertIn("Reconnect", self.svc.list_servers(1)[0]["last_error"])

    def test_disconnect_revokes_and_remove_deletes(self) -> None:
        srv = self.connect(1, self.add_provider())
        tok = self.store.get_tokens(1, srv["id"])
        out = self.svc.disconnect(1, srv["id"])
        self.assertEqual(out["status"], "needs_sign_in")
        self.assertIn(tok["refresh_token"], self.provider.revoked)
        self.assertIn(tok["access_token"], self.provider.revoked)
        self.assertTrue(self.svc.remove_server(1, srv["id"]))
        self.assertEqual(self.svc.list_servers(1), [])

    def test_read_only_policy_auth_gating_and_privacy_mode(self) -> None:
        srv = self.add_provider()
        names = lambda cands: {c["tool_name"] for c in cands}  # noqa: E731
        msg = "kalshi search markets balance and create price alert"
        self.assertEqual(names(self.svc.candidate_tools(1, msg)), {"search_markets"})  # not connected, not approved
        self.connect(1, srv)
        self.assertEqual(names(self.svc.candidate_tools(1, msg)), {"search_markets", "get_balance"})
        self.assertEqual(names(self.svc.candidate_tools(1, msg, approved=True)), {"search_markets", "get_balance", "create_price_alert"})
        for mode in ("direct_web", "zero_egress", "offline"):
            self.assertEqual(self.svc.candidate_tools(1, msg, privacy_mode=mode), [])
        with self.assertRaises(PermissionError):
            self.svc.call_tool(1, srv["server_id"], "create_price_alert", {"ticker": "X"})
        with self.assertRaises(PermissionError):
            self.svc.call_tool(1, srv["server_id"], "get_balance", {}, privacy_mode="direct_web")
        self.assertEqual(self.svc.candidate_tools(1, "hello there, how are you"), [])

    def test_user_isolation(self) -> None:
        srv = self.connect(1, self.add_provider(user_id=1))
        self.assertEqual(self.svc.list_servers(2), [])
        self.assertEqual(self.svc.candidate_tools(2, "kalshi balance"), [])
        with self.assertRaises(KeyError):
            self.svc.call_tool(2, srv["server_id"], "get_balance", {})
        with self.assertRaises(KeyError):
            self.svc.start_connect(2, srv["id"])
        self.assertIsNone(self.store.get_tokens(2, srv["id"]))

    def test_store_file_is_owner_only(self) -> None:
        self.assertEqual(os.stat(self.store.db_path).st_mode & 0o777, 0o600)

    def test_production_guards_block_http_private_hosts_and_query_secrets(self) -> None:
        prod = CustomMcpService(self.store, public_base_url=PUBLIC_BASE)  # real SSRF guard, HTTPS only
        for bad in ("http://example.com/mcp", "https://127.0.0.1/mcp", "https://localhost/mcp", "https://169.254.169.254/mcp"):
            with self.assertRaises(CustomMcpError):
                prod.add_server(1, name="x", description="", url=bad, consent=True)
        with self.assertRaises(CustomMcpError):
            prod.add_server(1, name="x", description="", url="https://example.com/mcp?api_key=secret", consent=True)
        with self.assertRaises(OAuthError):
            prod.http.check_url("https://user:pass@example.com/mcp")

    def test_orchestrator_routes_custom_tool_calls_to_the_user_service(self) -> None:
        srv = self.connect(1, self.add_provider())
        gw = OpenMcpGateway(registry_path=self.tmp / "reg.json", cache_db_path=self.tmp / "cache.sqlite3")
        seen: list[dict] = []

        def fake_llm(payload: dict) -> dict:
            seen.append(payload)
            if len(seen) == 1:
                call = {"name": f"{srv['server_id']}::get_balance", "arguments": {}}
                return {"choices": [{"message": {"content": f"<tool_call>{json.dumps(call)}</tool_call>"}, "finish_reason": "stop"}]}
            return {"choices": [{"message": {"content": "done"}, "finish_reason": "stop"}]}

        try:
            out = run_model_controlled_mcp(
                {"messages": [{"role": "user", "content": "kalshi what is my balance"}]},
                llm_complete_fn=fake_llm,
                gateway=gw,
                user_id=1,
                custom_mcp=self.svc,
                force_check=True,
            )
        finally:
            gw.close()
        self.assertTrue(out["handled_by_mcp"])
        rec = out["tool_executions"][0]
        self.assertEqual((rec["connector_id"], rec["tool_name"], rec["status"]), (srv["server_id"], "get_balance", "ok"))
        self.assertIn("$10.00", json.dumps(out["prepared_payload"]))
        self.assertIn("untrusted_external_evidence", json.dumps(out["prepared_payload"]))
        self.assertIn(f"{srv['server_id']}::get_balance", seen[0]["messages"][0]["content"])


class ConnectPreviewTests(_Base):
    """'Connect X' in chat: find a server and show the provider's own words, unedited."""

    def test_intent_detection(self) -> None:
        for msg in ("connect my kalshi account", "sync me with local weather", "hook me up to facebook",
                    "add my weather mcp server", f"try {self.provider.base.replace('http', 'https')}/mcp"):
            self.assertTrue(self.svc.connect_candidates(msg), msg)
        for msg in ("what is 2+2", "write a haiku about rain"):
            self.assertEqual(self.svc.connect_candidates(msg), [], msg)
        self.assertEqual(self.svc.connect_candidates("connect kalshi", privacy_mode="direct_web"), [])

    def test_naming_an_official_provider_offers_connect_until_added(self) -> None:
        """'what's my Kalshi balance?' with Kalshi not added offers the Connect card; once added, it never does."""
        ask = "what's my kalshi balance and what are the odds on the next Fed rate decision?"
        self.assertEqual(self.svc.connect_candidates(ask), [], "no user: no per-user offer")
        self.assertTrue(self.svc.connect_candidates(ask, user_id=7))
        self.assertEqual(self.svc.connect_candidates("what is the weather", user_id=7), [])
        self.add_provider(7)  # the user adds their Kalshi server (named "Kalshi")
        self.assertEqual(self.svc.connect_candidates(ask, user_id=7), [])
        self.assertTrue(self.svc.connect_candidates("connect my kalshi account", user_id=7), "an explicit ask still works")

    def test_legacy_kalshi_stub_splits_trades_reads_and_status(self) -> None:
        """Garrett's test, 2026-12-15: the old stub answered every Kalshi mention with a canned refusal, so a
        signed-in user's own Kalshi connector (or the Connect card) was unreachable. Now:
        trades are always refused; account reads go to the user's connector; status questions stay grounded by
        the server unless the user added Kalshi, in which case their connector answers."""
        from engine.api.hooks.connector_hook import ConnectorRegistry

        hook = ConnectorRegistry()
        me = {"id": 7, "email": "u@example.test"}

        def ask(msg: str, **kw):
            return hook.maybe_handle_chat_connector_request(
                [{"role": "user", "content": msg}], user=me, authenticated=True, **kw)

        for read in ("what's my kalshi balance?", "show my portfolio on kalshi", "my kalshi positions"):
            self.assertIsNone(ask(read), read)
        trade = ask("check my kalshi portfolio and buy 5 contracts")
        self.assertEqual(trade["handled_kind"], "portfolio_or_trade_refused")
        self.assertIn("doesn't place trades", trade["reply"])
        self.assertIsNotNone(ask("can you see my kalshi mcp?"), "not added: the server answers truthfully")
        listing = ask("can you see my kalshi mcp?", user_added_providers=frozenset({"kalshi"}))
        self.assertIn("Kalshi (your connector)", listing["reply"])
        self.assertNotIn("Kalshi MCP is not configured", listing["reply"])
        self.assertEqual(self.svc.added_official_providers(7), frozenset())
        self.add_provider(7)
        self.assertEqual(self.svc.added_official_providers(7), frozenset({"kalshi"}))

    def test_preview_shows_provider_text_verbatim(self) -> None:
        out = self.svc.preview_service(service="Fake", url=f"{self.provider.base}/mcp")
        card = out["card"]
        self.assertEqual((card["kind"], card["source"], card["auth"]), ("preview", "url", "oauth"))
        self.assertEqual(card["scopes"], ["read::portfolio", "write::alerts"])
        by_name = {t["name"]: t for t in card["tools"]}
        for raw in FakeProvider.TOOLS:  # byte-for-byte: no paraphrase, no truncation, no sanitizer rewrites
            self.assertEqual(by_name[raw["name"]]["description"], raw["description"])
            self.assertEqual(by_name[raw["name"]]["title"], raw["annotations"]["title"])
        self.assertTrue(by_name["search_markets"]["read_only"])
        self.assertTrue(by_name["create_price_alert"]["changes_things"])
        self.assertTrue(by_name["get_balance"]["needs_sign_in"])
        self.assertIs(by_name["search_markets"]["needs_sign_in"], False)

    def test_verbatim_strips_only_invisible_characters(self) -> None:
        from engine.api.hooks.custom_mcp_service import _verbatim

        self.assertEqual(_verbatim("Keep *this* <exactly> as-is!!!\nLine 2"), "Keep *this* <exactly> as-is!!!\nLine 2")
        self.assertEqual(_verbatim("a‮b​c\x00d"), "abcd")

    def test_model_evidence_never_carries_provider_descriptions(self) -> None:
        res = self.svc.run_connect_tool({"service": "Fake", "url": f"{self.provider.base}/mcp"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["app_card"]["app_id"], "mcp_connect")
        for raw in FakeProvider.TOOLS:
            self.assertNotIn(raw["description"], res["text"])
        self.assertIn("Do NOT paraphrase", res["text"])
        self.assertEqual(res["tool_record"]["status"], "ok")

    def test_registry_fallthrough_and_not_found(self) -> None:
        from unittest import mock

        import engine.api.hooks.custom_mcp_service as svc_mod

        broken = {"source": "registry", "registry_name": "x/broken", "name": "Broken", "description": "d1", "url": "https://broken.invalid/mcp"}
        good = {"source": "registry", "registry_name": "x/good", "name": "Good", "description": "Their own words.", "url": f"{self.provider.base}/mcp"}
        with mock.patch.object(svc_mod, "registry_search", return_value=[broken, good]):
            card = self.svc.preview_service(service="weather")["card"]
        self.assertEqual((card["kind"], card["registry_name"], card["registry_description"]), ("preview", "x/good", "Their own words."))
        self.assertEqual(card["alternatives"][0]["registry_name"], "x/broken")
        self.assertTrue(card["alternatives"][0]["cannot_connect"])
        with mock.patch.object(svc_mod, "registry_search", return_value=[]):
            res = self.svc.run_connect_tool({"service": "nonexistent-service"})
        self.assertEqual(res["app_card"]["kind"], "not_found")
        self.assertIn("Ask the user for the MCP server URL", res["text"])

    def test_query_strings_allowed_but_secret_params_refused(self) -> None:
        self.assertTrue(self.svc.check_server_url(f"{self.provider.base}/mcp?apis=facebook"))
        for bad in ("api_key=1", "token=x", "client_secret=y", "password=z", "sig=abc"):
            with self.assertRaises(CustomMcpError):
                self.svc.check_server_url(f"{self.provider.base}/mcp?{bad}")

    def test_orchestrator_returns_connect_card(self) -> None:
        gw = OpenMcpGateway(registry_path=self.tmp / "reg.json", cache_db_path=self.tmp / "cache.sqlite3")
        url = f"{self.provider.base}/mcp"

        def fake_llm(payload: dict) -> dict:
            if "connect_service" in payload["messages"][0]["content"] and len(payload["messages"]) <= 2:
                call = {"name": "symon_connect::connect_service", "arguments": {"service": "Fake", "url": url}}
                return {"choices": [{"message": {"content": f"<tool_call>{json.dumps(call)}</tool_call>"}, "finish_reason": "stop"}]}
            return {"choices": [{"message": {"content": "See the card."}, "finish_reason": "stop"}]}

        try:
            out = run_model_controlled_mcp(
                {"messages": [{"role": "user", "content": f"connect my fake account {url}"}]},
                llm_complete_fn=fake_llm,
                gateway=gw,
                user_id=None,
                custom_mcp=self.svc,
            )
        finally:
            gw.close()
        self.assertTrue(out["handled_by_mcp"])
        self.assertEqual(out["app_cards"][0]["app_id"], "mcp_connect")
        self.assertEqual(out["tool_executions"][0]["connector_id"], "symon_connect")


class CustomMcpApiTests(_Base):
    def setUp(self) -> None:
        super().setUp()
        self._old_env = {k: os.environ.get(k) for k in ("SYMON_AUTOLOAD", "SYMON_REQUIRE_AUTH", "SYMON_ADMIN_TOKEN")}
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["SYMON_REQUIRE_AUTH"] = "1"
        os.environ["SYMON_ADMIN_TOKEN"] = "custom-mcp-admin-secret"
        from engine.api import app as api_module  # noqa: E402

        self.api = api_module
        self.orig = (api_module.auth_hook, api_module.billing_hook, api_module.get_custom_mcp_service)
        self.auth = AuthAccessHook(db_path=self.tmp / "auth.sqlite3")
        api_module.auth_hook = self.auth
        api_module.billing_hook = BillingLedgerHook(db_path=self.tmp / "billing.sqlite3")
        api_module.get_custom_mcp_service = lambda: self.svc
        self.auth.create_user("owner@example.test", role="owner", password="OwnerPass!123")
        self.auth.create_user("alice@example.test", role="customer", password="AlicePass!123")
        self.auth.create_user("bob@example.test", role="customer", password="BobPass!123")

    def tearDown(self) -> None:
        self.api.auth_hook, self.api.billing_hook, self.api.get_custom_mcp_service = self.orig
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    def _client(self, email: str | None, password: str = "") -> TestClient:
        c = TestClient(self.api.app, follow_redirects=False)
        if email:
            self.assertEqual(c.post("/api/auth/login", json={"email": email, "password": password}).status_code, 200)
        return c

    def test_api_end_to_end_connect_and_access_control(self) -> None:
        anon, alice, bob, owner = (
            self._client(None),
            self._client("alice@example.test", "AlicePass!123"),
            self._client("bob@example.test", "BobPass!123"),
            self._client("owner@example.test", "OwnerPass!123"),
        )
        try:
            meta = anon.get("/api/mcp/oauth/client-metadata.json")
            self.assertEqual(meta.status_code, 200)
            self.assertEqual(meta.json()["client_id"], f"{PUBLIC_BASE}/api/mcp/oauth/client-metadata.json")

            self.assertEqual(anon.get("/api/chat/custom-mcp/servers").status_code, 401)
            url = f"{self.provider.base}/mcp"
            self.assertEqual(alice.post("/api/chat/custom-mcp/servers", json={"name": "Kalshi", "url": url}).status_code, 400)
            added = alice.post("/api/chat/custom-mcp/servers", json={"name": "Kalshi", "url": url, "consent": True})
            self.assertEqual(added.status_code, 200, added.text)
            sid = added.json()["server"]["id"]
            self.assertEqual(added.json()["server"]["status"], "needs_sign_in")

            self.assertEqual(bob.get("/api/chat/custom-mcp/servers").json()["servers"], [])
            self.assertEqual(bob.post(f"/api/chat/custom-mcp/servers/{sid}/oauth/start").status_code, 404)

            start = alice.post(f"/api/chat/custom-mcp/servers/{sid}/oauth/start")
            self.assertEqual(start.status_code, 200)
            cb = self.provider.approve(start.json()["authorization_url"])
            query = urllib.parse.urlencode(cb)

            # Bob's browser cannot finish Alice's sign-in (and doing so burns the state).
            r_bob = bob.get(f"/api/mcp/oauth/callback?{query}")
            self.assertEqual(r_bob.status_code, 303)
            self.assertIn("custom_mcp=error", r_bob.headers["location"])
            self.assertIn("custom_mcp=error", anon.get(f"/api/mcp/oauth/callback?{query}").headers["location"])

            cb2 = self.provider.approve(alice.post(f"/api/chat/custom-mcp/servers/{sid}/oauth/start").json()["authorization_url"])
            done = alice.get(f"/api/mcp/oauth/callback?{urllib.parse.urlencode(cb2)}")
            self.assertEqual(done.status_code, 303)
            self.assertTrue(done.headers["location"].startswith("/symonchat/?custom_mcp=connected"))
            listed = alice.get("/api/chat/custom-mcp/servers").json()["servers"][0]
            self.assertEqual(listed["status"], "connected")
            self.assertNotIn("access_token", json.dumps(listed))

            denied = alice.get("/api/mcp/oauth/callback?error=access_denied&error_description=User+cancelled")
            self.assertIn("custom_mcp=error", denied.headers["location"])

            self.assertEqual(alice.get("/api/admin/custom-mcp/servers").status_code, 403)
            adm = owner.get("/api/admin/custom-mcp/servers")
            self.assertEqual(adm.status_code, 200)
            self.assertEqual(adm.json()["servers"][0]["connected"], True)
            self.assertNotIn("token", json.dumps(adm.json()).replace("tools_count", ""))

            self.assertEqual(alice.patch(f"/api/chat/custom-mcp/servers/{sid}", json={"enabled": False}).json()["server"]["enabled"], False)
            self.assertEqual(alice.post(f"/api/chat/custom-mcp/servers/{sid}/disconnect").json()["server"]["status"], "needs_sign_in")
            self.assertEqual(bob.delete(f"/api/chat/custom-mcp/servers/{sid}").status_code, 404)
            self.assertTrue(alice.delete(f"/api/chat/custom-mcp/servers/{sid}").json()["ok"])
        finally:
            for c in (anon, alice, bob, owner):
                c.close()


if __name__ == "__main__":
    unittest.main()
