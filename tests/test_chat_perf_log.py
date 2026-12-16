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
        desktop_cgroup = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/app-org.chromium.Chromium-1234.scope\n"
        service_cgroup = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/symonstack.service\n"

        # Non-test process with no INVOCATION_ID -> disabled
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(perf, "_is_test_process", return_value=False),
            mock.patch.object(Path, "read_text", return_value=desktop_cgroup),
        ):
            self.assertIsNone(perf.log_path())
            perf.record_turn({"x": 1})  # must be a silent no-op

        # Non-test process with inherited desktop INVOCATION_ID (NOT symonstack.service) -> disabled
        with (
            mock.patch.dict(os.environ, {**env, "INVOCATION_ID": "desktop-scope-id"}, clear=True),
            mock.patch.object(perf, "_is_test_process", return_value=False),
            mock.patch.object(Path, "read_text", return_value=desktop_cgroup),
        ):
            self.assertIsNone(perf.log_path())

        # Non-test process genuinely inside symonstack.service -> enabled
        with (
            mock.patch.dict(os.environ, {**env, "INVOCATION_ID": "symonstack-inv-id"}, clear=True),
            mock.patch.object(perf, "_is_test_process", return_value=False),
            mock.patch.object(Path, "read_text", return_value=service_cgroup),
        ):
            self.assertEqual(perf.log_path(), perf.DEFAULT_LOG)

        # Reading still resolves DEFAULT_LOG outside the service
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(perf.log_path(for_reading=True), perf.DEFAULT_LOG)

    def test_test_run_cannot_write_to_live_engine_api_data_dir(self) -> None:
        """Regression guard: a test process must never write to engine/api/data/, even with
        an inherited desktop INVOCATION_ID or an accidental SYMON_CHAT_PERF_LOG pointing there."""
        live_log = perf.DEFAULT_LOG
        before_stat = (live_log.stat().st_size, live_log.stat().st_mtime_ns) if live_log.exists() else None
        open_spy = mock.MagicMock(side_effect=AssertionError("test run attempted to open live engine/api/data/"))

        # 1. Default env with inherited INVOCATION_ID (the exact desktop/IDE leak vector)
        with (
            mock.patch.dict(os.environ, {"INVOCATION_ID": "inherited-desktop-invocation"}),
            mock.patch.object(os, "open", open_spy),
        ):
            os.environ.pop("SYMON_CHAT_PERF_LOG", None)
            self.assertIsNone(perf.log_path())
            perf.record_turn({"model": "dummy-test", "tok_per_sec": 9999.0})
            open_spy.assert_not_called()

        # 2. Even if cgroup looks like symonstack.service, a test process must still be blocked
        service_cgroup = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/symonstack.service\n"
        with (
            mock.patch.dict(os.environ, {"INVOCATION_ID": "service-inv-id"}),
            mock.patch.object(Path, "read_text", return_value=service_cgroup),
            mock.patch.object(os, "open", open_spy),
        ):
            os.environ.pop("SYMON_CHAT_PERF_LOG", None)
            self.assertIsNone(perf.log_path())
            perf.record_turn({"model": "dummy-test", "tok_per_sec": 9999.0})
            open_spy.assert_not_called()

        # 3. Even an explicit SYMON_CHAT_PERF_LOG under engine/api/data/ is rejected in tests
        target_in_live = perf.LIVE_DATA_DIR / "accidental_test_perf.jsonl"
        with (
            mock.patch.dict(os.environ, {"SYMON_CHAT_PERF_LOG": str(target_in_live)}),
            mock.patch.object(os, "open", open_spy),
        ):
            self.assertIsNone(perf.log_path())
            perf.record_turn({"model": "dummy-test", "tok_per_sec": 9999.0})
            open_spy.assert_not_called()
        self.assertFalse(target_in_live.exists())

        # Confirm the live log file itself was completely untouched
        after_stat = (live_log.stat().st_size, live_log.stat().st_mtime_ns) if live_log.exists() else None
        self.assertEqual(before_stat, after_stat)

    def test_torch_importing_unittest_does_not_switch_production_logging_off(self) -> None:
        """The live engine imports torch, which imports unittest. That alone must not read as a test run."""
        import types
        service_cgroup = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/symonstack.service\n"
        uvicorn_main = types.SimpleNamespace(__spec__=types.SimpleNamespace(name="uvicorn.__main__"))
        env = {k: v for k, v in os.environ.items() if k not in ("SYMON_CHAT_PERF_LOG", "PYTEST_CURRENT_TEST")}
        self.assertIn("unittest", sys.modules)  # true here, and true in the live engine via torch
        with (
            mock.patch.dict(sys.modules, {"__main__": uvicorn_main}),
            mock.patch.dict(os.environ, {**env, "INVOCATION_ID": "service-inv-id"}, clear=True),
            mock.patch.object(Path, "read_text", return_value=service_cgroup),
        ):
            self.assertFalse(perf._is_test_process())
            self.assertEqual(perf.log_path(), perf.DEFAULT_LOG)
        self.assertTrue(perf._is_test_process(), "this unittest run itself is still detected")

    def test_rotates_past_limit(self) -> None:
        with mock.patch.dict(os.environ, {"SYMON_CHAT_PERF_LOG": str(self.path)}), mock.patch.object(perf, "MAX_BYTES", 50):
            for i in range(5):
                perf.record_turn({"i": i, "pad": "x" * 40})
        self.assertTrue(self.path.with_suffix(".jsonl.1").exists())


if __name__ == "__main__":
    unittest.main()
