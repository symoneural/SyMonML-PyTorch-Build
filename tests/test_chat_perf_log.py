#!/usr/bin/env python3
"""Chat performance log: privacy (no message text, hashed user), file mode, gating and rotation."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks import chat_perf_log as perf  # noqa: E402


class ChatPerfLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "perf.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_records_facts_not_text_with_hashed_user_and_0600(self) -> None:
        with mock.patch.dict(os.environ, {"SYMON_CHAT_PERF_LOG": str(self.path)}):
            perf.record_turn({"user": perf.user_tag({"id": 42, "email": "a@b.test"}), "ttft_ms": 900, "tok_per_sec": 48.0,
                              "mcp": perf.mcp_summary({"telemetry": {"candidates_count": 2},
                                                       "tool_executions": [{"connector_id": "s", "tool_name": "t", "status": "ok"}]})})
        line = json.loads(self.path.read_text().strip())
        self.assertEqual(oct(self.path.stat().st_mode & 0o777), "0o600")
        self.assertNotIn("a@b.test", json.dumps(line))
        self.assertEqual(len(line["user"]), 10)
        self.assertEqual(line["mcp"]["tools"][0]["tool"], "s::t")

    def test_off_outside_the_service_unless_configured(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ("SYMON_CHAT_PERF_LOG", "INVOCATION_ID")}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(perf.log_path())
            perf.record_turn({"x": 1})  # must be a silent no-op
        with mock.patch.dict(os.environ, {**env, "INVOCATION_ID": "abc"}, clear=True):
            self.assertEqual(perf.log_path(), perf.DEFAULT_LOG)

    def test_rotates_past_limit(self) -> None:
        with mock.patch.dict(os.environ, {"SYMON_CHAT_PERF_LOG": str(self.path)}), mock.patch.object(perf, "MAX_BYTES", 50):
            for i in range(5):
                perf.record_turn({"i": i, "pad": "x" * 40})
        self.assertTrue(self.path.with_suffix(".jsonl.1").exists())


if __name__ == "__main__":
    unittest.main()
