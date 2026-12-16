#!/usr/bin/env python3
"""Verify Flask portal request-body size limits reject oversized payloads with HTTP 413 before proxying."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from portal import flask_app  # noqa: E402


class _FakeBridge:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, int]] = []

    def request_stream(self, *, method, path, query_string, headers, body, client_ip, timeout):
        self.calls.append((method, path, len(body or b"")))
        return 200, [("Content-Type", "application/json")], iter([b'{"ok":true}'])


class FlaskBodyLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = flask_app.app.test_client()
        self.bridge = _FakeBridge()

    def test_global_max_content_length_configured_and_enforced(self) -> None:
        self.assertEqual(flask_app.app.config["MAX_CONTENT_LENGTH"], flask_app.PORTAL_MAX_CONTENT_BYTES)
        self.assertGreaterEqual(flask_app.PORTAL_MAX_CONTENT_BYTES, 20 * 1024 * 1024)

        with (
            mock.patch.dict(flask_app.app.config, {"MAX_CONTENT_LENGTH": 1024}),
            mock.patch.object(flask_app, "_use_api_stdio", return_value=True),
            mock.patch.object(flask_app, "get_api_stdio_bridge", return_value=self.bridge),
            mock.patch.object(flask_app, "_reconcile_transport_workers"),
        ):
            r_big = self.client.post("/api/chat", data=b"x" * 2048, content_type="application/json")
            self.assertEqual(r_big.status_code, 413)
            self.assertEqual(r_big.get_json()["error"], "Payload Too Large")
            self.assertEqual(self.bridge.calls, [], "oversized request must never reach the upstream bridge")

            r_ok = self.client.post("/api/chat", data=b'{"hi":1}', content_type="application/json")
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(len(self.bridge.calls), 1)

    def test_chat_shares_stricter_route_cap_rejects_before_proxy(self) -> None:
        with (
            mock.patch.object(flask_app, "SHARE_WRITE_MAX_BODY_BYTES", 512),
            mock.patch.object(flask_app, "_use_api_stdio", return_value=True),
            mock.patch.object(flask_app, "get_api_stdio_bridge", return_value=self.bridge),
            mock.patch.object(flask_app, "_reconcile_transport_workers"),
        ):
            r_big = self.client.post("/api/chat/shares", data=b"x" * 1024, content_type="application/json")
            self.assertEqual(r_big.status_code, 413)
            self.assertEqual(self.bridge.calls, [])

            r_put_big = self.client.put(
                "/api/chat/shares/" + "A" * 22, data=b"x" * 1024, content_type="application/json"
            )
            self.assertEqual(r_put_big.status_code, 413)
            self.assertEqual(self.bridge.calls, [])

            # Other API routes remain governed by the global cap, not the stricter share cap.
            r_other = self.client.post("/api/ide/upload", data=b"x" * 1024, content_type="application/octet-stream")
            self.assertEqual(r_other.status_code, 200)
            self.assertEqual(len(self.bridge.calls), 1)

            r_ok = self.client.post("/api/chat/shares", data=b'{"messages":[]}', content_type="application/json")
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(len(self.bridge.calls), 2)


if __name__ == "__main__":
    unittest.main()
