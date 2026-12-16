#!/usr/bin/env python3
"""Shared SymonChat links: owner-only create/update/stop, a public read that leaks nothing it shouldn't.

Through the real HTTP routes with real sessions on a fresh auth database, plus the portal's /share/<id>/ route.
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from engine.api import dependencies  # noqa: E402
from engine.api.hooks import chat_share_store  # noqa: E402
from engine.api.hooks.auth_hook import AuthAccessHook, SESSION_COOKIE_NAME  # noqa: E402
from engine.api.routes import chat_share  # noqa: E402

CONVERSATION = [
    {"role": "user", "content": "Integrate x^2 sin(x)", "uploadPreview": "data:image/png;base64,AAAA"},
    {"role": "assistant", "content": "Here it is.", "meta": "412 tok · 48 tok/s",
     "reasoning": "private chain of thought",
     "appCards": [
         {"app_id": "ravencalc", "kind": "compute", "title": "RavenCalc · Integrate",
          "request": {"operation": "integrate", "expression": "x**2*sin(x)"},
          "result": {"text": "-x**2*cos(x)", "latex": "-x^2\\cos x"}, "secret_field": "drop me"},
         {"app_id": "mcp_connect", "kind": "preview", "server_url": "https://example.test/mcp"},
     ],
     "toolExecutions": [{"connector_label": "RavenCalc", "tool_name": "ravencalc_compute", "status": "ok",
                         "latency_ms": 88.4, "arguments": {"token": "never-share"}}]},
    {"role": "assistant", "content": "Organized suggestion", "suggestState": {"mode": "confirm"}},
    {"role": "system", "content": "hidden system prompt"},
]


class ChatShareTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"SYMON_CHAT_SHARE_DB": str(Path(tmp.name) / "shares.sqlite3")})
        env.start()
        self.addCleanup(env.stop)
        chat_share_store._STORE = None
        self.addCleanup(setattr, chat_share_store, "_STORE", None)

        self.auth = AuthAccessHook(Path(tmp.name) / "auth.sqlite")
        rt = SimpleNamespace(auth_hook=self.auth, ADMIN_TOKEN="test-only", REQUIRE_AUTH_ENV=False)
        rt._extract_session_user = partial(dependencies.extract_session_user, rt)
        vars(rt).update(dependencies.make_auth_dependencies(rt))
        app = FastAPI()
        dependencies.register_security_middleware(app, rt, [])
        app.include_router(chat_share.build_router(rt))
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        self.alice = self.auth.create_user("alice@example.test", role="customer", password="AlicePass!123")
        self.bob = self.auth.create_user("bob@example.test", role="customer", password="BobPass!123")
        self.alice_session = self.auth.authenticate_and_create_session("alice@example.test", "AlicePass!123")[0]
        self.bob_session = self.auth.authenticate_and_create_session("bob@example.test", "BobPass!123")[0]

    def as_(self, session: str | None) -> TestClient:
        self.client.cookies.clear()
        if session:
            self.client.cookies.set(SESSION_COOKIE_NAME, session)
        return self.client

    def share(self, session: str, messages=CONVERSATION, title="Tank problem") -> dict:
        r = self.as_(session).post("/api/chat/shares", json={"title": title, "messages": messages})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_share_then_anyone_reads_a_clean_copy(self) -> None:
        made = self.share(self.alice_session)
        self.assertRegex(made["id"], r"^[A-Za-z0-9_-]{22}$")
        self.assertEqual(made["url"], f"/share/{made['id']}/")

        r = self.as_(None).get(f"/api/public/chat-shares/{made['id']}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertIn("noindex", r.headers["x-robots-tag"])
        doc = r.json()
        self.assertEqual(doc["title"], "Tank problem")
        self.assertEqual([m["role"] for m in doc["messages"]], ["user", "assistant"])
        body = r.text
        for leaked in ("alice", "owner", "private chain of thought", "base64", "hidden system prompt",
                       "never-share", "drop me", "Organized suggestion", "mcp_connect"):
            self.assertNotIn(leaked, body, leaked)
        self.assertIn("attachment", doc["messages"][0]["attachment_note"])
        card = doc["messages"][1]["appCards"][0]
        self.assertEqual((card["app_id"], card["result"]["text"]), ("ravencalc", "-x**2*cos(x)"))
        self.assertEqual(doc["messages"][1]["toolExecutions"][0],
                         {"connector_label": "RavenCalc", "tool_name": "ravencalc_compute", "status": "ok",
                          "connector_state": "", "read_only": True, "latency_ms": 88.4})

    def test_only_the_owner_can_update_or_stop_sharing(self) -> None:
        made = self.share(self.alice_session)
        new = [{"role": "user", "content": "updated"}, {"role": "assistant", "content": "ok"}]
        self.assertEqual(self.as_(self.bob_session).put(
            f"/api/chat/shares/{made['id']}", json={"title": "x", "messages": new}).status_code, 403)
        self.assertEqual(self.as_(self.bob_session).delete(f"/api/chat/shares/{made['id']}").status_code, 403)
        self.assertEqual(self.as_(None).delete(f"/api/chat/shares/{made['id']}").status_code, 401)

        r = self.as_(self.alice_session).put(f"/api/chat/shares/{made['id']}", json={"title": "v2", "messages": new})
        self.assertEqual((r.status_code, r.json()["id"]), (200, made["id"]), "same link after an update")
        self.assertEqual(self.as_(None).get(f"/api/public/chat-shares/{made['id']}").json()["messages"][0]["content"],
                         "updated")

        self.assertEqual([s["id"] for s in self.as_(self.alice_session).get("/api/chat/shares").json()["shares"]],
                         [made["id"]])
        self.assertEqual(self.as_(self.bob_session).get("/api/chat/shares").json()["shares"], [])

        self.assertEqual(self.as_(self.alice_session).delete(f"/api/chat/shares/{made['id']}").status_code, 200)
        self.assertEqual(self.as_(None).get(f"/api/public/chat-shares/{made['id']}").status_code, 404)
        self.assertEqual(self.as_(self.alice_session).put(
            f"/api/chat/shares/{made['id']}", json={"title": "x", "messages": new}).status_code, 404)

    def test_sign_in_required_and_limits_enforced(self) -> None:
        self.assertEqual(self.as_(None).post("/api/chat/shares", json={"messages": CONVERSATION}).status_code, 401)
        for bad in ([], [{"role": "system", "content": "x"}],
                    [{"role": "user", "content": "x" * (chat_share_store.MAX_MESSAGE_CHARS + 1)}],
                    [{"role": "user", "content": "x"}] * (chat_share_store.MAX_MESSAGES + 1)):
            r = self.as_(self.alice_session).post("/api/chat/shares", json={"messages": bad})
            self.assertEqual(r.status_code, 400, r.text[:200])

    def test_unknown_and_malformed_ids_are_404(self) -> None:
        for sid in ("x" * 22, "short", "../../etc/passwd", "a" * 23):
            self.assertEqual(self.as_(None).get(f"/api/public/chat-shares/{sid}").status_code, 404, sid)

    def test_store_file_is_private(self) -> None:
        self.share(self.alice_session)
        mode = os.stat(os.environ["SYMON_CHAT_SHARE_DB"]).st_mode & 0o777
        self.assertEqual(oct(mode), "0o600")


class SharePortalRouteTests(unittest.TestCase):
    """The portal serves /share/<22-char id>/ as the React page with noindex + no-referrer, and 404s the rest."""

    def test_share_route(self) -> None:
        from portal import flask_app

        client = flask_app.app.test_client()
        good = client.get("/share/" + "A" * 22 + "/")
        if good.status_code == 503:
            self.skipTest("React bundle not built in this checkout")
        self.assertEqual(good.status_code, 200)
        self.assertIn("noindex", good.headers.get("X-Robots-Tag", ""))
        self.assertEqual(good.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(client.get("/share/short/").status_code, 404)
        self.assertEqual(client.get("/share/").status_code, 404)
        self.assertTrue(re.match(r"30[18]", str(client.get("/share").status_code)))


if __name__ == "__main__":
    unittest.main()
