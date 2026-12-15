#!/usr/bin/env python3
"""Focused security & integration tests for the SymonOAuth zero-disk runtime.

Covers:
  - SecretBuffer ctypes.memset zeroization, redacted repr, and post-shred rejection
  - Linux process hardening (RLIMIT_CORE == 0, PR_SET_DUMPABLE == 0)
  - One-shot anonymous os.pipe() FD handoff (zero secrets in os.environ, FD closed)
  - RAM-only AF_UNIX broker (`0600` permissions, SO_PEERCRED, TTL expiry, shred + unlink)
  - Live authenticate-and-shred flow against real FastAPI `/api/auth/login` +
    `/api/auth/logout` + `/api/swarms/runs` through `bridges/mcp-outputs/swarms-mcp`
    with ZERO tokens on disk or in environment variables
  - Reversible KRunner replacement script `--dry-run` and syntax check
"""

from __future__ import annotations

import os
import resource
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
SWARMS_MCP_DIR = REPO_ROOT / "bridges" / "mcp-outputs" / "swarms-mcp"

for _p in (str(REPO_ROOT), str(API_DIR), str(SWARMS_MCP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import client as swarms_mcp_client
from hooks.auth_hook import AuthAccessHook
from hooks.swarms_runner import SwarmsAgentRunner, SwarmsService

from shared.auth.symonoauth import (
    SYMONOAUTH_FD_ENV,
    SYMONOAUTH_SOCKET_ENV,
    SecretBuffer,
    SymonOAuthAuthError,
    SymonOAuthBroker,
    SymonOAuthError,
    SymonOAuthVault,
    authenticate_symon_session,
    broker_get_secret,
    broker_shred,
    broker_status,
    get_runtime_secret,
    harden_process_memory,
    make_session_revoker,
    shred_process_vault,
    write_payload_pipe,
)
from tests.test_swarms_agent_integration import _InMemorySwarmsStore


class SymonOAuthCoreSecurityTests(unittest.TestCase):
    def tearDown(self) -> None:
        shred_process_vault()

    def test_secret_buffer_zeroizes_and_redacts(self) -> None:
        secret = "super-sensitive-credential-999"
        buf = SecretBuffer(secret)
        self.assertEqual(repr(buf), "<SecretBuffer [REDACTED]>")
        self.assertNotIn(secret, repr(buf))
        self.assertEqual(buf.reveal_str(), secret)

        buf.shred()
        self.assertTrue(buf.is_shredded)
        self.assertEqual(repr(buf), "<SecretBuffer [SHREDDED]>")
        with self.assertRaises(SymonOAuthError):
            buf.reveal_str()
        # Double shred must remain idempotent
        buf.shred()

    def test_process_memory_hardening_on_linux(self) -> None:
        status = harden_process_memory()
        self.assertTrue(status["core_disabled"])
        self.assertEqual(resource.getrlimit(resource.RLIMIT_CORE), (0, 0))
        if sys.platform.startswith("linux"):
            self.assertTrue(status["non_dumpable"])

    def test_one_shot_pipe_fd_handoff_leaves_zero_env_secrets(self) -> None:
        shred_process_vault()
        read_fd = write_payload_pipe(
            {
                "DATABASE_URL": "postgresql://ephemeral@127.0.0.1:5432/db",
                "OPENAI_API_KEY": "sk-pipe-only-secret",
            }
        )
        with mock.patch.dict(
            os.environ,
            {
                SYMONOAUTH_FD_ENV: str(read_fd),
                "DATABASE_URL": "",
                "OPENAI_API_KEY": "",
            },
            clear=False,
        ):
            dsn = get_runtime_secret("DATABASE_URL", allow_broker=False)
            key = get_runtime_secret("OPENAI_API_KEY", allow_broker=False)
            self.assertEqual(dsn, "postgresql://ephemeral@127.0.0.1:5432/db")
            self.assertEqual(key, "sk-pipe-only-secret")
            # SYMONOAUTH_FD must be scrubbed immediately after first ingestion
            self.assertNotIn(SYMONOAUTH_FD_ENV, os.environ)
            # FD must be closed
            with self.assertRaises(OSError):
                os.fstat(read_fd)

    def test_broker_unix_socket_permissions_status_and_shred(self) -> None:
        with tempfile.TemporaryDirectory(prefix="symonoauth-test-") as td:
            sock_path = Path(td) / "broker.sock"
            revoked = threading.Event()
            vault = SymonOAuthVault(ttl_sec=60)
            vault.set_secret("OPENAI_API_KEY", "sk-ram-broker-secret")
            vault.add_revoke_callback(revoked.set)

            broker = SymonOAuthBroker(vault, socket_path=sock_path, ttl_sec=60)
            broker.start()
            try:
                mode = stat.S_IMODE(sock_path.stat().st_mode)
                self.assertEqual(mode, 0o600)

                st = broker_status(socket_path=sock_path)
                assert st is not None
                self.assertTrue(st["active"])
                self.assertEqual(st["keys"], ["OPENAI_API_KEY"])
                self.assertNotIn("sk-ram-broker-secret", str(st))

                fetched = broker_get_secret("OPENAI_API_KEY", socket_path=sock_path)
                self.assertEqual(fetched, "sk-ram-broker-secret")

                self.assertTrue(broker_shred(socket_path=sock_path))
                self.assertTrue(revoked.wait(timeout=3.0))
                deadline = time.monotonic() + 2.0
                while sock_path.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(sock_path.exists())
                self.assertIsNone(broker_get_secret("OPENAI_API_KEY", socket_path=sock_path))
            finally:
                broker.shred_and_stop()

    def test_vault_auto_shreds_on_ttl_expiry(self) -> None:
        revoked = False

        def _mark() -> None:
            nonlocal revoked
            revoked = True

        vault = SymonOAuthVault(ttl_sec=1)
        vault.set_secret("OPENAI_API_KEY", "sk-short-lived")
        vault.add_revoke_callback(_mark)
        self.assertEqual(vault.get("OPENAI_API_KEY"), "sk-short-lived")
        time.sleep(1.1)
        self.assertIsNone(vault.get("OPENAI_API_KEY"))
        self.assertTrue(revoked)
        self.assertEqual(vault.keys(), [])


class SymonOAuthEndToEndApiTests(unittest.TestCase):
    """End-to-end live authenticate -> shred password -> Swarms MCP -> revoke/logout test."""

    def setUp(self) -> None:
        shred_process_vault()
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "SYMON_AUTOLOAD": "0",
                "SYMON_REQUIRE_AUTH": "1",
                "OPENAI_MODEL": "gpt-4o-mini",
            },
            clear=False,
        )
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

        import app as api_module  # type: ignore[import-not-found]

        self.api_module = api_module
        self._tmp = tempfile.TemporaryDirectory(prefix="symonoauth-e2e-")
        self.addCleanup(self._tmp.cleanup)

        self._orig_auth = api_module.auth_hook
        self._orig_service = api_module.swarms_service
        self._orig_req_auth = api_module.REQUIRE_AUTH_ENV

        api_module.REQUIRE_AUTH_ENV = True
        api_module.auth_hook = AuthAccessHook(db_path=Path(self._tmp.name) / "auth.sqlite3")
        api_module.auth_hook.create_user("garrett@example.com", role="owner", password="ZeroDiskPassword123!")

        class _StubAgent:
            def __init__(self, **kwargs: Any) -> None:
                self.kwargs = kwargs

            def run(self, task: str) -> str:
                return f"ram-authed:{task}"

        store = _InMemorySwarmsStore()
        api_module.swarms_service = SwarmsService(store=store, runner=SwarmsAgentRunner(agent_factory=_StubAgent))

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            self.port = int(s.getsockname()[1])

        config = uvicorn.Config(api_module.app, host="127.0.0.1", port=self.port, log_level="error")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()

        deadline = time.monotonic() + 5.0
        while not self.server.started and time.monotonic() < deadline:
            time.sleep(0.02)

        self.addCleanup(self._cleanup_server)

    def _cleanup_server(self) -> None:
        shred_process_vault()
        self.server.should_exit = True
        self.thread.join(timeout=5.0)
        self.api_module.auth_hook = self._orig_auth
        self.api_module.swarms_service = self._orig_service
        self.api_module.REQUIRE_AUTH_ENV = self._orig_req_auth

    def test_authenticate_shreds_password_and_powers_swarms_mcp_then_revokes(self) -> None:
        base_url = f"http://127.0.0.1:{self.port}"

        # Wrong password still shreds password buffer immediately
        bad_pw = SecretBuffer("wrong-password")
        with self.assertRaises(SymonOAuthAuthError):
            authenticate_symon_session(base_url, "garrett@example.com", bad_pw)
        self.assertTrue(bad_pw.is_shredded)

        # Valid login shreds password buffer immediately & returns ephemeral session
        good_pw = SecretBuffer("ZeroDiskPassword123!")
        session_buf, user = authenticate_symon_session(base_url, "garrett@example.com", good_pw)
        self.assertTrue(good_pw.is_shredded)
        self.assertEqual(user.get("email"), "garrett@example.com")

        captured_session_for_replay = session_buf.reveal_str()

        sock_path = Path(self._tmp.name) / "symonoauth.sock"
        vault = SymonOAuthVault(ttl_sec=120)
        vault.add_revoke_callback(make_session_revoker(base_url, session_buf))
        vault.set_secret("SYMON_SESSION_COOKIE", session_buf)
        vault.set_secret("OPENAI_API_KEY", "sk-ram-only-openai-key")
        broker = SymonOAuthBroker(vault, socket_path=sock_path, ttl_sec=120)
        broker.start()
        try:
            with mock.patch.dict(
                os.environ,
                {
                    SYMONOAUTH_SOCKET_ENV: str(sock_path),
                    "SYMON_API_URL": base_url,
                    "SYMON_API_TOKEN": "",
                    "SYMON_ADMIN_TOKEN": "",
                    "OPENAI_API_KEY": "",
                },
                clear=False,
            ):
                # MCP client has ZERO static tokens — authenticates strictly from RAM broker!
                mcp_client = swarms_mcp_client.SwarmsApiClient(base_url=base_url)
                started = mcp_client.start_run(task="Verify zero-disk auth", agent_name="OAuth-Check", wait=True)
                self.assertEqual(started["status"], "completed")
                self.assertEqual(started["result"], "ram-authed:Verify zero-disk auth")

                fetched = mcp_client.get_run(started["id"])
                self.assertEqual(fetched["id"], started["id"])

                # Shred broker -> revokes server session via /api/auth/logout and deletes socket
                self.assertTrue(broker_shred(socket_path=sock_path))
                deadline = time.monotonic() + 3.0
                while sock_path.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(sock_path.exists())

                # Subsequent MCP call fails cleanly (no session)
                with self.assertRaises(swarms_mcp_client.SwarmsApiClientError):
                    mcp_client.get_run(started["id"])

                # Even replaying the old session cookie directly must now return 401!
                import urllib.error
                import urllib.request

                replay_req = urllib.request.Request(
                    f"{base_url}/api/swarms/runs/{started['id']}",
                    headers={"Cookie": f"symon_session={captured_session_for_replay}"},
                    method="GET",
                )
                with self.assertRaises(urllib.error.HTTPError) as http_ctx:
                    urllib.request.urlopen(replay_req, timeout=5.0)
                self.assertEqual(http_ctx.exception.code, 401)
        finally:
            broker.shred_and_stop()

    def test_krunner_replacement_script_dry_run_and_syntax(self) -> None:
        script = REPO_ROOT / "scripts" / "symonoauth_replace_krunner.sh"
        syntax = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        dry = subprocess.run(["bash", str(script), "--dry-run"], capture_output=True, text=True, check=False)
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertIn("Dry-Run Plan", dry.stdout)
        self.assertIn("--rollback", dry.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
