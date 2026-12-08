#!/usr/bin/env python3
"""Deterministic progressive-streaming regression tests.

These unittests prove that chat SSE responses from both the authed
``/v1/chat/completions`` route and the guest ``/api/chat/guest`` route arrive
as multiple time-separated chunks rather than being buffered and flushed
only at the end of the generator. A regression that collapses streaming
(for example, a reverse-proxy or middleware that buffers SSE) would make
``last_time - first_time`` approach zero and this assertion would catch it.

The timing is produced by ``StubStreamingModelHook`` (tests/_stub_api_runner.py)
which honors ``SYMON_STUB_DELTA_DELAY_MS`` and yields three content deltas
("Stubbed ", "stream ", "reply."). Two inter-chunk gaps of ~75ms give a
measured spread > 40ms end-to-end even with CI slack.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
TESTS_DIR = Path(__file__).resolve().parent
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

# Env MUST be set before importing app so AuthAccessHook/BillingLedgerHook
# pick up temp DB paths and the stub-backed pytorch pathway is chosen.
_TMP = tempfile.TemporaryDirectory()
os.environ["SYMON_AUTOLOAD"] = "0"
os.environ["CUDA_VISIBLE_DEVICES"] = ""
os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "pytorch"
os.environ["SYMON_STUB_DELTA_DELAY_MS"] = "75"
os.environ["SYMON_AUTH_DB"] = str(Path(_TMP.name) / "auth.sqlite3")
os.environ["SYMON_BILLING_DB"] = str(Path(_TMP.name) / "billing.sqlite3")

from fastapi.testclient import TestClient  # noqa: E402

from hooks.auth_hook import AuthAccessHook  # noqa: E402
from hooks.billing_hook import BillingLedgerHook  # noqa: E402

import app as api_module  # noqa: E402

from _stub_api_runner import StubStreamingModelHook  # noqa: E402


EXPECTED_TEXT = "Stubbed stream reply."
MIN_DELTAS = 2
MIN_SPREAD_SECONDS = 0.040


def _collect_stream_deltas(stream_ctx) -> tuple[list[float], list[str], int]:
    """Iterate SSE lines, timestamp each content-delta line, return spreads."""
    times: list[float] = []
    texts: list[str] = []
    status_code: int = 0
    with stream_ctx as resp:
        status_code = resp.status_code
        if status_code != 200:
            return times, texts, status_code
        for raw_line in resp.iter_lines():
            line = raw_line if isinstance(raw_line, str) else raw_line.decode("utf-8", errors="replace")
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                continue
            try:
                obj = json.loads(payload)
            except json.JSONDecodeError:
                continue
            choices = obj.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}
            text = delta.get("content")
            if isinstance(text, str) and text:
                times.append(time.perf_counter())
                texts.append(text)
    return times, texts, status_code


class ProgressiveStreamingTests(unittest.TestCase):
    """End-to-end timing checks that SSE arrives chunk-by-chunk."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp_holder = _TMP  # keep temp dir alive for the module
        cls._orig_model = api_module.model_hook
        cls._orig_auth = api_module.auth_hook
        cls._orig_bill = api_module.billing_hook
        cls._orig_backend = api_module.CHAT_DEFAULT_BACKEND

        cls.auth = AuthAccessHook(Path(os.environ["SYMON_AUTH_DB"]))
        cls.billing = BillingLedgerHook(Path(os.environ["SYMON_BILLING_DB"]))
        api_module.model_hook = StubStreamingModelHook()
        api_module.auth_hook = cls.auth
        api_module.billing_hook = cls.billing
        api_module.CHAT_DEFAULT_BACKEND = "pytorch"

    def setUp(self) -> None:
        # Reset the in-process guest-turn counter so this test's guest call is not
        # blocked by quota consumed by earlier tests in the same process (e.g.
        # test_guest_trial_limit which legitimately exhausts the IP bucket).
        with api_module._GUEST_LOCK:
            api_module._GUEST_USAGE.clear()

    @classmethod
    def tearDownClass(cls) -> None:
        api_module.model_hook = cls._orig_model
        api_module.auth_hook = cls._orig_auth
        api_module.billing_hook = cls._orig_bill
        api_module.CHAT_DEFAULT_BACKEND = cls._orig_backend
        try:
            cls._tmp_holder.cleanup()
        except OSError:
            pass

    # ---- test 1: authed /v1/chat/completions progressive stream ----
    def test_authed_v1_stream_progressive(self) -> None:
        email = "owner-stream@example.test"
        password = "Pass!1234"
        self.auth.create_user(email, role="owner", password=password)

        client = TestClient(api_module.app)
        login = client.post("/api/auth/login", json={"email": email, "password": password})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertIn("symon_session", client.cookies, "login did not set session cookie")

        req_body = {
            "messages": [{"role": "user", "content": "timing test"}],
            "stream": True,
            "max_tokens": 32,
            "temperature": 0.0,
        }
        times, texts, status = _collect_stream_deltas(
            client.stream("POST", "/v1/chat/completions", json=req_body)
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(
            len(times), MIN_DELTAS,
            f"expected >= {MIN_DELTAS} content deltas, got {len(times)}: {texts!r}",
        )
        spread = times[-1] - times[0]
        joined = "".join(texts)
        self.addCleanup(
            lambda s=spread, n=len(times): print(
                f"[authed_v1_stream] deltas={n} spread={s * 1000:.1f}ms"
            )
        )
        self.assertGreater(
            spread, MIN_SPREAD_SECONDS,
            f"authed stream arrived in <{MIN_SPREAD_SECONDS * 1000:.0f}ms "
            f"spread={spread * 1000:.1f}ms -> streaming collapsed into one chunk",
        )
        self.assertIn(EXPECTED_TEXT, joined)

    # ---- test 2: guest /api/chat/guest progressive stream ----
    def test_guest_stream_progressive(self) -> None:
        client = TestClient(api_module.app)
        req_body = {
            "messages": [{"role": "user", "content": "timing test"}],
            "stream": True,
            "max_tokens": 32,
            "temperature": 0.0,
        }
        times, texts, status = _collect_stream_deltas(
            client.stream("POST", "/api/chat/guest", json=req_body)
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(
            len(times), MIN_DELTAS,
            f"expected >= {MIN_DELTAS} guest content deltas, got {len(times)}: {texts!r}",
        )
        spread = times[-1] - times[0]
        joined = "".join(texts)
        self.addCleanup(
            lambda s=spread, n=len(times): print(
                f"[guest_stream] deltas={n} spread={s * 1000:.1f}ms"
            )
        )
        self.assertGreater(
            spread, MIN_SPREAD_SECONDS,
            f"guest stream arrived in <{MIN_SPREAD_SECONDS * 1000:.0f}ms "
            f"spread={spread * 1000:.1f}ms -> streaming collapsed into one chunk",
        )
        self.assertIn(EXPECTED_TEXT, joined)


if __name__ == "__main__":
    unittest.main(verbosity=2)
