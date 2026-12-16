#!/usr/bin/env python3
"""Tests for server-side session-scoped connector grounding, anti-hallucination
guardrails, allowlisted read-only tool attribution, and the exact screenshot
two-turn + non-tool follow-up flow.

Covers all 4 local read-only connector fixture states:
  - not_configured (default production state; browser Plugins bookmarks do NOT connect)
  - needs_sign_in (signed-out 401 + signed-in session-unauthenticated state)
  - connected + allowlisted read-only tool call with real execution attribution
  - unavailable / error state (probe failure & tool exception; zero invented results)
Plus:
  - Session isolation (User A's fixture does NOT leak to User B)
  - Strict portfolio / trading refusal
  - StreamingStopGuard against role-echo, invented speakers (\nKalshi:, \nMachine:),
    split-chunk control tags, and unverified Google-search prose claims
  - Exact screenshot flow: Hello -> "can you see my kalshi mcp?" -> normal non-tool follow-up
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
from engine.api.hooks.chat_guard import (  # noqa: E402
    NATIVE_STOP_SEQUENCES,
    UNVERIFIED_TOOL_CLAIM_NOTICE,
    StreamingStopGuard,
    contains_unverified_tool_claim,
    format_symon_prompt,
    strip_at_stop,
)
from engine.api.hooks.connector_hook import ConnectorRegistry, is_connector_status_inquiry  # noqa: E402


class _FakeModelServer(BaseHTTPRequestHandler):
    """Local fake llama-server `/v1/completions` handler for isolated tests."""

    reply_text = "Hi! How can I help you today?"
    calls: list[dict] = []

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        body = json.dumps({"data": [{"id": "symon-test-fixture"}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        self.__class__.calls.append(body)
        reply = self.__class__.reply_text
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            # Stream in small 3-char chunks to stress chunk-boundary guards
            for i in range(0, len(reply), 3):
                part = reply[i : i + 3]
                chunk = {
                    "id": "cmpl-fixture",
                    "model": "symon-test-fixture",
                    "choices": [{"index": 0, "text": part, "finish_reason": None}],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                self.wfile.flush()
            end_chunk = {
                "id": "cmpl-fixture",
                "model": "symon-test-fixture",
                "choices": [{"index": 0, "text": "", "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
            }
            self.wfile.write(f"data: {json.dumps(end_chunk)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        resp = {
            "id": "cmpl-fixture",
            "model": "symon-test-fixture",
            "choices": [{"index": 0, "text": reply, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
        }
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _parse_sse(raw_text: str) -> tuple[str, list[dict], dict | None]:
    content_parts: list[str] = []
    tool_execs: list[dict] = []
    usage = None
    for line in raw_text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            continue
        obj = json.loads(payload)
        choices = obj.get("choices") or []
        if choices:
            delta = (choices[0].get("delta") or {}).get("content") or ""
            if delta:
                content_parts.append(delta)
        if obj.get("tool_executions"):
            tool_execs.extend(obj["tool_executions"])
        if obj.get("usage"):
            usage = obj["usage"]
    return "".join(content_parts), tool_execs, usage


class ChatGuardSpeakerAndClaimUnitTests(unittest.TestCase):
    def test_streaming_guard_stops_invented_speakers_and_role_echo_across_chunks(self) -> None:
        raw = "Here is a normal first line.\nKalshi: Sure, I checked!\nMachine: I ran a Google search."
        guard = StreamingStopGuard(NATIVE_STOP_SEQUENCES, strip_leading_space=True)
        out = "".join(guard.feed(ch) for ch in raw) + guard.flush()
        self.assertTrue(guard.stopped)
        self.assertEqual(out, "Here is a normal first line.")
        self.assertNotIn("Kalshi:", out)
        self.assertNotIn("Machine:", out)
        self.assertNotIn("Google search", out)

    def test_streaming_guard_stops_role_echo_assistant_and_preserves_prose_labels(self) -> None:
        raw_echo = "Good answer.\nAssistant: Another unsolicited turn."
        g1 = StreamingStopGuard(NATIVE_STOP_SEQUENCES)
        out1 = "".join(g1.feed(ch) for ch in raw_echo) + g1.flush()
        self.assertTrue(g1.stopped)
        self.assertEqual(out1, "Good answer.")

        raw_prose = "Three primary colors:\nNote: These are subtractive primaries.\nRed: warm"
        g2 = StreamingStopGuard(NATIVE_STOP_SEQUENCES)
        out2 = "".join(g2.feed(ch) for ch in raw_prose) + g2.flush()
        self.assertFalse(g2.stopped)
        self.assertEqual(out2, raw_prose)

    def test_strip_at_stop_preserves_fenced_code_blocks(self) -> None:
        code_reply = "Here is Python:\n```python\nResult: int = 42\nKalshi: str = 'ignored inside code'\n```"
        trimmed, hit, _ = strip_at_stop(code_reply)
        self.assertFalse(hit)
        self.assertEqual(trimmed, code_reply)

    def test_unverified_tool_claim_detector_and_sft_prompt_format(self) -> None:
        self.assertTrue(contains_unverified_tool_claim("I did a Google search and found the price."))
        self.assertTrue(contains_unverified_tool_claim("I connected to your Kalshi account just now."))
        self.assertFalse(contains_unverified_tool_claim("Symon cannot run web searches or access Kalshi."))

        prompt = format_symon_prompt(
            [
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello!"},
                {"role": "user", "content": "Follow up"},
            ],
            include_eot_between_turns=True,
        )
        self.assertEqual(prompt, "User: Hi\nAssistant: Hello!<|endoftext|>\nUser: Follow up\nAssistant:")


class ConnectorGroundingApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-conn-test-")
        self.tmp_dir = Path(self._tmp.name)
        self.auth = AuthAccessHook(db_path=self.tmp_dir / "auth.sqlite3")
        self.billing = BillingLedgerHook(db_path=self.tmp_dir / "billing.sqlite3")
        self.connectors = ConnectorRegistry()

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            self.fake_port = s.getsockname()[1]

        _FakeModelServer.calls = []
        _FakeModelServer.reply_text = "Hi! How can I help you today?"
        self.srv = ThreadingHTTPServer(("127.0.0.1", self.fake_port), _FakeModelServer)
        self.srv_thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.srv_thread.start()

        self._old_env = {
            k: os.environ.get(k)
            for k in ("SYMON_AUTOLOAD", "CPP_BASE_URL", "SYMON_CHAT_DEFAULT_BACKEND", "SYMON_CHAT_MODEL_LABEL")
        }
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{self.fake_port}"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        os.environ["SYMON_CHAT_MODEL_LABEL"] = "Symon Fixture Model"

        from engine.api import app as api_module  # noqa: E402

        self.api_module = api_module
        self._orig = (
            api_module.auth_hook,
            api_module.billing_hook,
            api_module.connector_hook,
            api_module.CHAT_DEFAULT_BACKEND,
            api_module.CHAT_MODEL_LABEL,
        )
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        api_module.connector_hook = self.connectors
        api_module.CHAT_DEFAULT_BACKEND = "cpp"
        api_module.CHAT_MODEL_LABEL = "Symon Fixture Model"

        self.tok_a, self.user_a = self.auth.register_customer("conn-a@example.test", "StrongPass!123")
        self.billing.credit_tokens(
            user_id=self.user_a["id"], email=self.user_a["email"], tokens=500, kind="admin_grant", note="seed"
        )
        self.tok_b, self.user_b = self.auth.register_customer("conn-b@example.test", "StrongPass!123")
        self.billing.credit_tokens(
            user_id=self.user_b["id"], email=self.user_b["email"], tokens=500, kind="admin_grant", note="seed"
        )

    def tearDown(self) -> None:
        (
            self.api_module.auth_hook,
            self.api_module.billing_hook,
            self.api_module.connector_hook,
            self.api_module.CHAT_DEFAULT_BACKEND,
            self.api_module.CHAT_MODEL_LABEL,
        ) = self._orig
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.srv.shutdown()
        self.srv.server_close()
        self._tmp.cleanup()

    def _client(self, token: str | None = None) -> TestClient:
        c = TestClient(self.api_module.app)
        if token:
            c.cookies.set("symon_session", token)
        return c

    def test_1_signed_out_connector_status_returns_401_needs_sign_in(self) -> None:
        c = self._client()
        r = c.get("/api/chat/connectors")
        self.assertEqual(r.status_code, 401)
        data = r.json()
        self.assertEqual(data["state"], "needs_sign_in")
        self.assertFalse(data["authenticated"])

        # Anonymous chat request still refused 401
        r2 = c.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Can you see my Kalshi MCP?"}], "stream": False},
        )
        self.assertEqual(r2.status_code, 401)

    def test_2_default_not_configured_state_and_exact_screenshot_plus_followup_flow(self) -> None:
        c = self._client(self.tok_a)

        # GET /api/chat/connectors reports Kalshi MCP honestly as not_configured
        r_conn = c.get("/api/chat/connectors")
        self.assertEqual(r_conn.status_code, 200)
        by_id = {x["id"]: x for x in r_conn.json()["connectors"]}
        self.assertEqual(by_id["kalshi_mcp"]["state"], "not_configured")
        self.assertFalse(by_id["kalshi_mcp"]["wired_to_symon"])
        self.assertEqual(by_id["kalshi_mcp"]["reference_endpoint"], "https://api.elections.kalshi.com/mcp")

        # Turn 1: "Hello" -> goes to real model (NOT hardcoded), ZERO tool_executions
        _FakeModelServer.calls = []
        _FakeModelServer.reply_text = "Hi there! What would you like to work on?"
        r1 = c.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Hello"}], "stream": True},
        )
        self.assertEqual(r1.status_code, 200)
        t1_text, t1_tools, _ = _parse_sse(r1.text)
        self.assertEqual(len(_FakeModelServer.calls), 1, "Turn 1 'Hello' must invoke the model, not be hardcoded")
        self.assertEqual(t1_text, "Hi there! What would you like to work on?")
        self.assertEqual(t1_tools, [])
        bal_after_t1 = self.billing.get_balance(self.user_a["id"])
        self.assertLess(bal_after_t1, 500)

        # Turn 2: "can you see my kalshi mcp?" -> grounded upstream by server, model NOT called!
        r2 = c.post(
            "/v1/chat/completions",
            json={
                "messages": [
                    {"role": "user", "content": "Hello"},
                    {"role": "assistant", "content": t1_text},
                    {"role": "user", "content": "can you see my kalshi mcp?"},
                ],
                "stream": True,
            },
        )
        self.assertEqual(r2.status_code, 200)
        t2_text, t2_tools, t2_usage = _parse_sse(r2.text)
        self.assertEqual(len(_FakeModelServer.calls), 1, "Connector status query must NOT fall through to free-text LLM")
        self.assertIn("not configured", t2_text.lower())
        self.assertIn("tools picker", t2_text.lower())
        self.assertNotIn("Kalshi:", t2_text)
        self.assertNotIn("Machine:", t2_text)
        self.assertFalse(contains_unverified_tool_claim(t2_text))
        self.assertEqual(len(t2_tools), 1)
        self.assertEqual(t2_tools[0]["connector_id"], "kalshi_mcp")
        self.assertEqual(t2_tools[0]["connector_state"], "not_configured")
        self.assertEqual(t2_tools[0]["tool_name"], "connector_status_check")
        self.assertTrue(t2_tools[0]["verified"])
        self.assertTrue(t2_tools[0]["read_only"])
        self.assertEqual(t2_usage["total_tokens"], 0)
        self.assertEqual(self.billing.get_balance(self.user_a["id"]), bal_after_t1, "Status check must not charge wallet tokens")

        # Turn 3: normal non-tool follow-up -> goes back to model cleanly with ZERO tool_executions!
        _FakeModelServer.reply_text = "2 + 2 equals 4."
        r3 = c.post(
            "/v1/chat/completions",
            json={
                "messages": [
                    {"role": "user", "content": "Hello"},
                    {"role": "assistant", "content": t1_text},
                    {"role": "user", "content": "can you see my kalshi mcp?"},
                    {"role": "assistant", "content": t2_text},
                    {"role": "user", "content": "What is 2 + 2?"},
                ],
                "stream": True,
            },
        )
        self.assertEqual(r3.status_code, 200)
        t3_text, t3_tools, _ = _parse_sse(r3.text)
        self.assertEqual(len(_FakeModelServer.calls), 2, "Non-tool follow-up must route back to the model")
        self.assertEqual(t3_text, "2 + 2 equals 4.")
        self.assertEqual(t3_tools, [])

    def test_3_fixture_states_needs_sign_in_unavailable_and_connected_with_allowlisted_tool(self) -> None:
        scope_a = f"user:{self.user_a['id']}"
        ca = self._client(self.tok_a)
        cb = self._client(self.tok_b)

        # State A: needs_sign_in (session-scoped)
        self.connectors.set_session_connector(scope_a, "kalshi_mcp", "needs_sign_in")
        r_need = ca.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Can you see my Kalshi MCP?"}], "stream": False},
        )
        self.assertEqual(r_need.status_code, 200)
        body_need = r_need.json()
        self.assertIn("needs sign-in", body_need["choices"][0]["message"]["content"].lower())
        self.assertEqual(body_need["tool_executions"][0]["connector_state"], "needs_sign_in")

        # State B: unavailable / error
        self.connectors.set_session_connector(
            scope_a,
            "kalshi_mcp",
            "unavailable",
            evidence="fixture_probe:http_503",
        )
        r_err = ca.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Can you see my Kalshi MCP?"}], "stream": False},
        )
        self.assertEqual(r_err.status_code, 200)
        body_err = r_err.json()
        self.assertIn("unavailable", body_err["choices"][0]["message"]["content"].lower())
        self.assertEqual(body_err["tool_executions"][0]["connector_state"], "unavailable")

        # State C: connected (User A only!) + allowlisted read-only tool call with visible attribution
        invocations: list[tuple[str, dict]] = []

        def _fake_kalshi_readonly(tool_name: str, args: dict) -> dict:
            invocations.append((tool_name, args))
            return {"summary": "Exchange active, trading_active=true (local read-only fixture)"}

        self.connectors.set_session_connector(
            scope_a,
            "kalshi_mcp",
            "connected",
            evidence="fixture_session:verified_readonly",
            allowlisted_tools=["get_exchange_status"],
            handler=_fake_kalshi_readonly,
        )

        # User A sees connected
        r_conn_a = ca.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Can you see my Kalshi MCP?"}], "stream": False},
        )
        self.assertIn("connected", r_conn_a.json()["choices"][0]["message"]["content"].lower())
        self.assertEqual(r_conn_a.json()["tool_executions"][0]["connector_state"], "connected")

        # Session isolation: User B STILL sees not_configured!
        r_conn_b = cb.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Can you see my Kalshi MCP?"}], "stream": False},
        )
        self.assertIn("not configured", r_conn_b.json()["choices"][0]["message"]["content"].lower())
        self.assertEqual(r_conn_b.json()["tool_executions"][0]["connector_state"], "not_configured")

        # Allowlisted read-only tool execution for User A (streamed)
        r_tool = ca.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Check Kalshi exchange status"}], "stream": True},
        )
        self.assertEqual(r_tool.status_code, 200)
        tool_text, tool_recs, _ = _parse_sse(r_tool.text)
        self.assertEqual(len(invocations), 1)
        self.assertEqual(invocations[0][0], "get_exchange_status")
        self.assertIn("Exchange active", tool_text)
        self.assertEqual(len(tool_recs), 1)
        self.assertEqual(tool_recs[0]["tool_name"], "get_exchange_status")
        self.assertEqual(tool_recs[0]["status"], "ok")
        self.assertTrue(tool_recs[0]["read_only"])
        self.assertTrue(tool_recs[0]["verified"])

        # Real portfolio / trading request MUST be refused even when connected
        r_trade = ca.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Check my Kalshi portfolio and buy 5 contracts"}], "stream": False},
        )
        self.assertIn("does not access real portfolios", r_trade.json()["choices"][0]["message"]["content"].lower())
        self.assertEqual(len(invocations), 1, "Refused portfolio/trade request must never invoke handler")

        # Tool runtime exception -> honest unavailable error, zero fabricated result
        def _failing_handler(tool_name: str, args: dict) -> dict:
            raise TimeoutError("fixture timeout")

        self.connectors.set_session_connector(
            scope_a,
            "kalshi_mcp",
            "connected",
            allowlisted_tools=["get_exchange_status"],
            handler=_failing_handler,
        )
        r_fail = ca.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Check Kalshi exchange status"}], "stream": False},
        )
        body_fail = r_fail.json()
        self.assertIn("unavailable", body_fail["choices"][0]["message"]["content"].lower())
        self.assertIn("TimeoutError", body_fail["choices"][0]["message"]["content"])
        self.assertEqual(body_fail["tool_executions"][0]["status"], "error")

    def test_4_web_search_refused_upstream_and_unverified_model_prose_blocked(self) -> None:
        c = self._client(self.tok_a)
        _FakeModelServer.calls = []

        # Upstream refusal of explicit web search request
        r_web = c.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Search Google for today's weather in Miami."}], "stream": False},
        )
        self.assertEqual(r_web.status_code, 200)
        self.assertEqual(len(_FakeModelServer.calls), 0)
        self.assertIn("no web search was performed", r_web.json()["choices"][0]["message"]["content"].lower())

        # Second line of defense: if free-text model prose claims a Google search or invents speakers, guard stops it!
        _FakeModelServer.reply_text = "I did a Google search and found the answer.\nKalshi: Hello!\nMachine: Bye!"
        r_guard_stream = c.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "Tell me something random."}], "stream": True},
        )
        self.assertEqual(r_guard_stream.status_code, 200)
        g_text, g_tools, _ = _parse_sse(r_guard_stream.text)
        self.assertEqual(g_tools, [])
        self.assertIn(UNVERIFIED_TOOL_CLAIM_NOTICE, g_text)
        self.assertNotIn("Kalshi:", g_text)
        self.assertNotIn("Machine:", g_text)

    def test_5_connector_status_guard_does_not_hijack_technical_prompts(self) -> None:
        # Legitimate concise status checks still short-circuit to server-verified connectors.
        for q in (
            "What tools are connected?",
            "List my MCP connectors",
            "Can you see my plugins?",
            "Check connector status",
            "Which MCP servers are enabled?",
        ):
            self.assertTrue(is_connector_status_inquiry(q), f"Expected status inquiry: {q!r}")

        # Long transcripts, URL `&list=` params, toolchains, and technical MCP SDK questions must reach the model.
        transcript = (
            "I believe we need to do something like this "
            "(https://www.youtube.com/watch?v=u1rzYRz83kc&list=PLD4M5FoHz-TxMfBFrDKfIS_GLY25Qsfyj&index=4) "
            "we will need a tool chain that allows cross compiling with other tools, "
            "the integration folks hand you an image and I am sure I want to connect over SSH "
            + ("populate_sdk sysroot details " * 12)
        )
        for q in (
            transcript,
            "What MCP Python SDK should I use, fastmcp or python-sdk?",
            "How do I list tools in an MCP server?",
            "Can you build a Yocto toolchain and connect over SSH?",
        ):
            self.assertFalse(is_connector_status_inquiry(q), f"Must not hijack technical prompt: {q[:80]!r}")

        c = self._client(self.tok_a)
        _FakeModelServer.calls = []
        _FakeModelServer.reply_text = "Yes, populate_sdk generates the matching Standard SDK."
        r = c.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": transcript}], "stream": False},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(_FakeModelServer.calls), 1, "Transcript must invoke the model, not list_session_connectors")
        self.assertIn("populate_sdk", r.json()["choices"][0]["message"]["content"])

        # Confirm a genuine status check still short-circuits without calling the model.
        _FakeModelServer.calls = []
        r_status = c.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "What tools are connected?"}], "stream": False},
        )
        self.assertEqual(r_status.status_code, 200)
        self.assertEqual(len(_FakeModelServer.calls), 0)
        self.assertEqual(r_status.json()["tool_executions"][0]["tool_name"], "list_session_connectors")


if __name__ == "__main__":
    unittest.main()
