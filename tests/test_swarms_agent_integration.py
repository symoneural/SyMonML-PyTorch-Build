#!/usr/bin/env python3
"""Focused unit and integration tests for the Swarms AI agent API and Antigravity MCP server.

Covers:
  - Server-side OPENAI_API_KEY / OPENAI_MODEL config validation and Swarms SDK adapter
  - Neon Postgres DSN normalization and idempotent SQL migrations (tested against an
    ephemeral local PostgreSQL 17 cluster when initdb/pg_ctl are available)
  - Authenticated FastAPI routes (/api/swarms/runs, /api/swarms/runs/{run_id}):
    input validation, strict server-side model enforcement, per-user isolation,
    sanitized failure persistence, and non-blocking async event-loop behavior
  - Antigravity IDE stdio MCP server (run_swarms_agent, get_swarms_run) delegating
    over HTTP to the API without duplicating business logic
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

try:
    import httpx
except ImportError:
    import httpx2 as httpx  # type: ignore[no-redef]
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
SWARMS_MCP_DIR = REPO_ROOT / "bridges" / "mcp-outputs" / "swarms-mcp"

for _p in (str(REPO_ROOT), str(SWARMS_MCP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import client as swarms_mcp_client
import server as swarms_mcp_server
from engine.api.hooks.auth_hook import AuthAccessHook
from engine.api.hooks.swarms_runner import (
    SwarmsAgentRunner,
    SwarmsConfigurationError,
    SwarmsExecutionError,
    SwarmsService,
    resolve_openai_api_key,
    resolve_openai_model,
)
from engine.api.hooks.swarms_store import (
    SwarmsRunStore,
    SwarmsStoreConfigError,
    apply_migrations,
    prepare_neon_dsn,
)


class _InMemorySwarmsStore(SwarmsRunStore):
    """Thread-safe in-memory stand-in matching SwarmsRunStore contracts for fast API tests."""

    def __init__(self) -> None:
        super().__init__(dsn="postgresql://user:pass@localhost:5432/test")
        self._lock = threading.Lock()
        self._rows: dict[str, dict[str, Any]] = {}

    def ensure_schema(self) -> None:
        return None

    def _public(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "task": row["task"],
            "agent_name": row["agent_name"],
            "model_name": row["model_name"],
            "status": row["status"],
            "result": row["result"],
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "updated_at": row["updated_at"],
        }

    def create_run(
        self,
        *,
        run_id: str,
        owner_user_id: int,
        owner_email: str,
        task: str,
        agent_name: str,
        system_prompt: str,
        model_name: str,
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        normalized_id = str(uuid.UUID(run_id))
        row: dict[str, Any] = {
            "id": normalized_id,
            "owner_user_id": int(owner_user_id),
            "owner_email": owner_email,
            "task": task,
            "agent_name": agent_name,
            "system_prompt": system_prompt,
            "model_name": model_name,
            "status": "queued",
            "result": None,
            "error_message": None,
            "created_at": now,
            "started_at": None,
            "completed_at": None,
            "updated_at": now,
        }
        with self._lock:
            self._rows[normalized_id] = row
            return self._public(row)

    def mark_running(self, run_id: str) -> dict[str, Any] | None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            row = self._rows.get(run_id)
            if row is None:
                return None
            row["status"] = "running"
            row["started_at"] = now
            row["updated_at"] = now
            return self._public(row)

    def mark_completed(self, run_id: str, *, result: str) -> dict[str, Any] | None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            row = self._rows.get(run_id)
            if row is None:
                return None
            row["status"] = "completed"
            row["result"] = result
            row["error_message"] = None
            row["completed_at"] = now
            row["updated_at"] = now
            return self._public(row)

    def mark_failed(self, run_id: str, *, error_message: str) -> dict[str, Any] | None:
        now = datetime.now(UTC).isoformat()
        with self._lock:
            row = self._rows.get(run_id)
            if row is None:
                return None
            row["status"] = "failed"
            row["error_message"] = error_message
            row["completed_at"] = now
            row["updated_at"] = now
            return self._public(row)

    def get_run(
        self,
        run_id: str,
        *,
        owner_user_id: int | None = None,
        allow_any_owner: bool = False,
    ) -> dict[str, Any] | None:
        try:
            normalized = str(uuid.UUID(str(run_id).strip()))
        except (ValueError, AttributeError):
            return None
        with self._lock:
            row = self._rows.get(normalized)
            if row is None:
                return None
            if not allow_any_owner and row["owner_user_id"] != owner_user_id:
                return None
            return self._public(row)


class SwarmsConfigAndRunnerTests(unittest.TestCase):
    def test_prepare_neon_dsn_validates_and_enforces_sslmode(self) -> None:
        with self.assertRaises(SwarmsStoreConfigError):
            prepare_neon_dsn("")
        with self.assertRaises(SwarmsStoreConfigError):
            prepare_neon_dsn("sqlite:///tmp/bad.db")
        with self.assertRaises(SwarmsStoreConfigError):
            prepare_neon_dsn("postgresql:///nohost")

        neon_no_ssl = "postgresql://user:pass@ep-cool-1234.us-east-2.aws.neon.tech/neondb"
        prepared = prepare_neon_dsn(neon_no_ssl)
        self.assertIn("sslmode=require", prepared)

        local_pg = "postgresql://user:pass@127.0.0.1:5432/symon"
        self.assertEqual(prepare_neon_dsn(local_pg), local_pg)

    def test_server_side_openai_env_resolution(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_openai_model(), "gpt-4o-mini")
            with self.assertRaises(SwarmsConfigurationError):
                resolve_openai_api_key()

        with mock.patch.dict(
            os.environ,
            {"OPENAI_API_KEY": "sk-test-env-key", "OPENAI_MODEL": "gpt-4.1-mini"},
            clear=True,
        ):
            self.assertEqual(resolve_openai_api_key(), "sk-test-env-key")
            self.assertEqual(resolve_openai_model(), "gpt-4.1-mini")

        with (
            mock.patch.dict(os.environ, {"OPENAI_MODEL": "bad model; drop"}, clear=True),
            self.assertRaises(SwarmsConfigurationError),
        ):
            resolve_openai_model()

    def test_runner_uses_env_config_and_sanitizes_exceptions(self) -> None:
        captured_kwargs: dict[str, Any] = {}

        class _FakeAgent:
            def __init__(self, **kwargs: Any) -> None:
                captured_kwargs.update(kwargs)

            def run(self, task: str) -> str:
                return f"done:{task}"

        runner = SwarmsAgentRunner(agent_factory=_FakeAgent)
        with mock.patch.dict(
            os.environ,
            {
                "OPENAI_API_KEY": "sk-super-secret-value",
                "OPENAI_MODEL": "gpt-4o",
                "SWARMS_DEFAULT_MAX_LOOPS": "2",
            },
            clear=True,
        ):
            result, model = runner.run_sync(
                task="Analyze latency",
                agent_name="Perf-Agent",
                system_prompt="Be concise.",
            )

        self.assertEqual(result, "done:Analyze latency")
        self.assertEqual(model, "gpt-4o")
        self.assertEqual(captured_kwargs["model_name"], "gpt-4o")
        self.assertEqual(captured_kwargs["llm_api_key"], "sk-super-secret-value")
        self.assertEqual(captured_kwargs["max_loops"], 2)
        self.assertFalse(captured_kwargs["autosave"])
        self.assertFalse(captured_kwargs["print_on"])
        self.assertFalse(captured_kwargs["verbose"])
        self.assertEqual(captured_kwargs["output_type"], "final")

        class _FailingAgent:
            def __init__(self, **kwargs: Any) -> None:
                pass

            def run(self, task: str) -> str:
                raise RuntimeError("Upstream 401 with sk-super-secret-value and stack details")

        failing_runner = SwarmsAgentRunner(agent_factory=_FailingAgent)
        with (
            mock.patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "sk-super-secret-value", "OPENAI_MODEL": "gpt-4o"},
                clear=True,
            ),
            self.assertRaises(SwarmsExecutionError) as ctx,
        ):
            failing_runner.run_sync(task="Trigger failure")
        self.assertEqual(ctx.exception.public_message, "Agent execution failed.")
        self.assertNotIn("sk-super-secret-value", str(ctx.exception))

    def test_real_swarms_sdk_agent_constructor_compatibility(self) -> None:
        try:
            import swarms  # noqa: F401
        except ImportError:
            self.skipTest("swarms SDK not installed in this Python interpreter")

        runner = SwarmsAgentRunner()
        with (
            mock.patch.dict(
                os.environ,
                {"OPENAI_API_KEY": "sk-dummy-for-init-only", "OPENAI_MODEL": "gpt-4o-mini"},
                clear=False,
            ),
            mock.patch("swarms.Agent.run", return_value="real-sdk-ok") as mock_run,
        ):
            out, model = runner.run_sync(
                task="Check real Agent constructor",
                agent_name="SDK-Check",
                system_prompt="Return ok.",
            )
        self.assertEqual(out, "real-sdk-ok")
        self.assertEqual(model, "gpt-4o-mini")
        mock_run.assert_called_once_with("Check real Agent constructor")


class SwarmsPostgresMigrationIntegrationTests(unittest.TestCase):
    """Tests SQL migration idempotency and CRUD persistence against a real ephemeral Postgres 17."""

    _pg_dir: tempfile.TemporaryDirectory[str] | None = None
    _pg_ctl: str | None = None
    _dsn: str = ""

    @classmethod
    def setUpClass(cls) -> None:
        initdb = "/usr/lib/postgresql/17/bin/initdb"
        pg_ctl = "/usr/lib/postgresql/17/bin/pg_ctl"
        if not (os.access(initdb, os.X_OK) and os.access(pg_ctl, os.X_OK)):
            raise unittest.SkipTest("PostgreSQL 17 initdb/pg_ctl binaries unavailable")
        try:
            import psycopg  # noqa: F401
        except ImportError as exc:
            raise unittest.SkipTest(f"psycopg not installed: {exc}") from exc

        cls._pg_ctl = pg_ctl
        cls._pg_dir = tempfile.TemporaryDirectory(prefix="symon-pg17-swarms-")
        base = Path(cls._pg_dir.name)
        data_dir = base / "data"
        sock_dir = base / "sock"
        sock_dir.mkdir(parents=True, exist_ok=True)
        log_file = base / "pg.log"

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = int(s.getsockname()[1])

        subprocess.run(
            [initdb, "-D", str(data_dir), "-U", "swarms_test", "--auth=trust", "--encoding=UTF8"],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            [
                pg_ctl,
                "-D",
                str(data_dir),
                "-l",
                str(log_file),
                "-o",
                f"-h 127.0.0.1 -p {port} -k {sock_dir}",
                "start",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        cls._dsn = f"postgresql://swarms_test@127.0.0.1:{port}/postgres"

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._pg_dir is not None and cls._pg_ctl is not None:
            data_dir = Path(cls._pg_dir.name) / "data"
            subprocess.run(
                [cls._pg_ctl, "-D", str(data_dir), "-m", "immediate", "stop"],
                check=False,
                capture_output=True,
            )
            cls._pg_dir.cleanup()

    def test_idempotent_migrations_and_crud_lifecycle(self) -> None:
        first = apply_migrations(self._dsn)
        self.assertEqual(first, ["001_create_swarms_runs.sql"])
        second = apply_migrations(self._dsn)
        self.assertEqual(second, [])

        # Verify standalone migration CLI reports already up to date cleanly
        cli = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "migrate_swarms_db.py")],
            env={**os.environ, "DATABASE_URL": self._dsn},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(cli.returncode, 0, cli.stdout + cli.stderr)
        self.assertIn("up to date", cli.stdout)

        store = SwarmsRunStore(dsn=self._dsn)
        run_id = str(uuid.uuid4())
        created = store.create_run(
            run_id=run_id,
            owner_user_id=101,
            owner_email="alice@example.com",
            task="Summarize Postgres WAL",
            agent_name="DB-Analyst",
            system_prompt="Be factual.",
            model_name="gpt-4o-mini",
        )
        self.assertEqual(created["id"], run_id)
        self.assertEqual(created["status"], "queued")
        self.assertIsNotNone(created["created_at"])
        self.assertIsNone(created["result"])

        running = store.mark_running(run_id)
        self.assertIsNotNone(running)
        assert running is not None
        self.assertEqual(running["status"], "running")
        self.assertIsNotNone(running["started_at"])

        completed = store.mark_completed(run_id, result="WAL ensures durability.")
        self.assertIsNotNone(completed)
        assert completed is not None
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"], "WAL ensures durability.")
        self.assertIsNotNone(completed["completed_at"])

        # Owner isolation & admin visibility
        self.assertIsNotNone(store.get_run(run_id, owner_user_id=101, allow_any_owner=False))
        self.assertIsNone(store.get_run(run_id, owner_user_id=202, allow_any_owner=False))
        self.assertIsNotNone(store.get_run(run_id, owner_user_id=202, allow_any_owner=True))
        self.assertIsNone(store.get_run("not-a-valid-uuid", owner_user_id=101, allow_any_owner=True))

        # Failure recording
        failed_id = str(uuid.uuid4())
        store.create_run(
            run_id=failed_id,
            owner_user_id=101,
            owner_email="alice@example.com",
            task="Fail cleanly",
            agent_name="DB-Analyst",
            system_prompt="",
            model_name="gpt-4o-mini",
        )
        failed = store.mark_failed(failed_id, error_message="Agent execution failed.")
        assert failed is not None
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error_message"], "Agent execution failed.")
        self.assertIsNotNone(failed["completed_at"])


class SwarmsApiEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env_patch = mock.patch.dict(
            os.environ,
            {
                "SYMON_AUTOLOAD": "0",
                "SYMON_REQUIRE_AUTH": "1",
                "OPENAI_API_KEY": "sk-test-api-key",
                "OPENAI_MODEL": "gpt-4o-mini",
            },
            clear=False,
        )
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

        from engine.api import app as api_module

        self.api_module = api_module
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-swarms-api-")
        self.addCleanup(self._tmp.cleanup)

        self._orig_auth = api_module.auth_hook
        self._orig_service = api_module.swarms_service
        self._orig_req_auth = api_module.REQUIRE_AUTH_ENV

        api_module.REQUIRE_AUTH_ENV = True
        api_module.auth_hook = AuthAccessHook(db_path=Path(self._tmp.name) / "auth.sqlite3")
        self.store = _InMemorySwarmsStore()
        self.captured_calls: list[dict[str, Any]] = []
        self.fake_delay = 0.0
        self.fake_error: Exception | None = None

        parent = self

        class _StubAgent:
            def __init__(self, **kwargs: Any) -> None:
                parent.captured_calls.append(kwargs)

            def run(self, task: str) -> str:
                if parent.fake_delay > 0:
                    time.sleep(parent.fake_delay)
                if parent.fake_error is not None:
                    raise parent.fake_error
                return f"swarms-result:{task}"

        self.runner = SwarmsAgentRunner(agent_factory=_StubAgent)
        api_module.swarms_service = SwarmsService(store=self.store, runner=self.runner)

        self.cust_a = api_module.auth_hook.create_user("alice@example.com", role="customer", password="Password123!")
        self.cust_b = api_module.auth_hook.create_user("bob@example.com", role="customer", password="Password123!")
        self.owner = api_module.auth_hook.create_user("owner@example.com", role="owner", password="Password123!")
        self.cust_a_key = api_module.auth_hook.create_customer_api_token(int(self.cust_a["id"]), "alice-cli")["token"]
        self.cust_b_key = api_module.auth_hook.create_customer_api_token(int(self.cust_b["id"]), "bob-cli")["token"]
        self.owner_key = api_module.auth_hook.create_api_token(int(self.owner["id"]), "owner-key", scope="symontraining")["token"]

        self.addCleanup(self._restore_api_module)

    def _restore_api_module(self) -> None:
        self.api_module.auth_hook = self._orig_auth
        self.api_module.swarms_service = self._orig_service
        self.api_module.REQUIRE_AUTH_ENV = self._orig_req_auth

    def test_auth_validation_and_server_side_model_enforcement(self) -> None:
        with TestClient(self.api_module.app) as client:
            # Unauthenticated -> 401
            self.assertEqual(client.post("/api/swarms/runs", json={"task": "hello"}).status_code, 401)
            self.assertEqual(client.get(f"/api/swarms/runs/{uuid.uuid4()}").status_code, 401)

            headers = {"Authorization": f"Bearer {self.cust_a_key}"}

            # Blank task -> 422
            self.assertEqual(
                client.post("/api/swarms/runs", json={"task": "   "}, headers=headers).status_code,
                422,
            )
            # Invalid agent_name -> 422
            self.assertEqual(
                client.post(
                    "/api/swarms/runs",
                    json={"task": "Valid task", "agent_name": "../bad"},
                    headers=headers,
                ).status_code,
                422,
            )
            # Client-supplied model / model_name forbidden -> 422
            self.assertEqual(
                client.post(
                    "/api/swarms/runs",
                    json={"task": "Valid task", "model": "gpt-4"},
                    headers=headers,
                ).status_code,
                422,
            )
            self.assertEqual(
                client.post(
                    "/api/swarms/runs",
                    json={"task": "Valid task", "model_name": "gpt-4"},
                    headers=headers,
                ).status_code,
                422,
            )

    def test_start_retrieve_owner_isolation_and_failure_sanitization(self) -> None:
        with TestClient(self.api_module.app) as client:
            h_a = {"Authorization": f"Bearer {self.cust_a_key}"}
            h_b = {"Authorization": f"Bearer {self.cust_b_key}"}
            h_owner = {"Authorization": f"Bearer {self.owner_key}"}

            # Async background start (202 Accepted)
            start = client.post(
                "/api/swarms/runs",
                json={"task": "Review release notes", "agent_name": "Release-QA"},
                headers=h_a,
            )
            self.assertEqual(start.status_code, 202, start.text)
            self.assertEqual(start.headers.get("cache-control"), "no-store")
            body = start.json()
            self.assertEqual(body["status"], "queued")
            self.assertEqual(body["agent_name"], "Release-QA")
            self.assertEqual(body["model_name"], "gpt-4o-mini")
            run_id = body["id"]

            # Background task ran in TestClient -> retrieve completed run
            fetched = client.get(f"/api/swarms/runs/{run_id}", headers=h_a)
            self.assertEqual(fetched.status_code, 200)
            fbody = fetched.json()
            self.assertEqual(fbody["status"], "completed")
            self.assertEqual(fbody["result"], "swarms-result:Review release notes")
            self.assertIsNotNone(fbody["started_at"])
            self.assertIsNotNone(fbody["completed_at"])

            # Cross-customer isolation -> 404; Owner -> 200
            self.assertEqual(client.get(f"/api/swarms/runs/{run_id}", headers=h_b).status_code, 404)
            self.assertEqual(client.get(f"/api/swarms/runs/{run_id}", headers=h_owner).status_code, 200)

            # Record failure without exposing internal error details or secrets
            self.fake_error = RuntimeError("SECRET_LEAK_TOKEN_999 psycopg traceback details")
            fail_resp = client.post(
                "/api/swarms/runs",
                json={"task": "Run failing task", "agent_name": "Fail-Check", "wait": True},
                headers=h_a,
            )
            self.assertEqual(fail_resp.status_code, 200)
            fail_body = fail_resp.json()
            self.assertEqual(fail_body["status"], "failed")
            self.assertEqual(fail_body["error_message"], "Agent execution failed.")
            self.assertNotIn("SECRET_LEAK_TOKEN_999", fail_resp.text)
            self.assertNotIn("traceback", fail_resp.text.lower())

    def test_missing_openai_key_returns_sanitized_503(self) -> None:
        with (
            mock.patch.dict(os.environ, {"OPENAI_API_KEY": ""}, clear=False),
            TestClient(self.api_module.app) as client,
        ):
            h_a = {"Authorization": f"Bearer {self.cust_a_key}"}
            resp = client.post("/api/swarms/runs", json={"task": "Need key"}, headers=h_a)
            self.assertEqual(resp.status_code, 503)
            self.assertEqual(resp.json()["detail"], "Swarms agent service is not configured.")

    def test_async_handler_does_not_block_event_loop_during_agent_execution(self) -> None:
        self.fake_delay = 0.35

        async def _run_concurrent_check() -> tuple[int, float, int, str]:
            transport = httpx.ASGITransport(app=self.api_module.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
                headers = {"Authorization": f"Bearer {self.cust_a_key}"}
                slow_task = asyncio.create_task(
                    ac.post(
                        "/api/swarms/runs",
                        json={"task": "Long blocking agent call", "wait": True},
                        headers=headers,
                    )
                )
                await asyncio.sleep(0.05)
                t0 = time.monotonic()
                health_resp = await ac.get("/health")
                health_elapsed = time.monotonic() - t0
                run_resp = await slow_task
                return health_resp.status_code, health_elapsed, run_resp.status_code, run_resp.json()["status"]

        health_code, health_elapsed, run_code, run_status = asyncio.run(_run_concurrent_check())
        self.assertEqual(health_code, 200)
        self.assertLess(health_elapsed, 0.2, f"/health was blocked for {health_elapsed:.3f}s")
        self.assertEqual(run_code, 200)
        self.assertEqual(run_status, "completed")


class SwarmsMcpServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.recorded_requests: list[dict[str, Any]] = []
        self.expected_token = "symon_live_mcp_test_secret_token"
        parent = self

        class _FakeApiHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def _send(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                auth = self.headers.get("Authorization", "")
                parent.recorded_requests.append({"method": "POST", "path": self.path, "auth": auth, "body": body})
                if auth != f"Bearer {parent.expected_token}":
                    self._send(401, {"detail": "Authentication required."})
                    return
                self._send(
                    202,
                    {
                        "ok": True,
                        "id": "11111111-2222-3333-4444-555555555555",
                        "task": body.get("task"),
                        "agent_name": body.get("agent_name"),
                        "model_name": "gpt-4o-mini",
                        "status": "queued",
                        "result": None,
                        "error_message": None,
                        "created_at": "2026-12-14T00:00:00+00:00",
                        "started_at": None,
                        "completed_at": None,
                        "updated_at": "2026-12-14T00:00:00+00:00",
                    },
                )

            def do_GET(self) -> None:
                auth = self.headers.get("Authorization", "")
                parent.recorded_requests.append({"method": "GET", "path": self.path, "auth": auth})
                if auth != f"Bearer {parent.expected_token}":
                    self._send(401, {"detail": "Authentication required."})
                    return
                if self.path == "/api/swarms/runs/11111111-2222-3333-4444-555555555555":
                    self._send(
                        200,
                        {
                            "ok": True,
                            "id": "11111111-2222-3333-4444-555555555555",
                            "task": "Audit architecture",
                            "agent_name": "Architect",
                            "model_name": "gpt-4o-mini",
                            "status": "completed",
                            "result": "Looks clean.",
                            "error_message": None,
                            "created_at": "2026-12-14T00:00:00+00:00",
                            "started_at": "2026-12-14T00:00:01+00:00",
                            "completed_at": "2026-12-14T00:00:02+00:00",
                            "updated_at": "2026-12-14T00:00:02+00:00",
                        },
                    )
                    return
                self._send(404, {"detail": "Swarms run not found."})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeApiHandler)
        self.port = int(self.httpd.server_address[1])
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def test_mcp_protocol_and_api_delegation(self) -> None:
        api_client = swarms_mcp_client.SwarmsApiClient(
            base_url=f"http://127.0.0.1:{self.port}",
            api_token=self.expected_token,
        )

        # initialize + notification + tools/list
        init = swarms_mcp_server.handle_jsonrpc(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            api_client=api_client,
        )
        assert init is not None
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(init["result"]["serverInfo"]["name"], "symon-swarms-mcp")

        self.assertIsNone(
            swarms_mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "method": "notifications/initialized"}, api_client=api_client)
        )

        listed = swarms_mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, api_client=api_client)
        assert listed is not None
        tools = {t["name"]: t for t in listed["result"]["tools"]}
        self.assertEqual(set(tools.keys()), {"run_swarms_agent", "get_swarms_run"})
        self.assertNotIn("model", tools["run_swarms_agent"]["inputSchema"]["properties"])
        self.assertNotIn("model_name", tools["run_swarms_agent"]["inputSchema"]["properties"])

        # Reject unsupported model override at MCP boundary too
        bad_call = swarms_mcp_server.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "run_swarms_agent", "arguments": {"task": "hi", "model": "gpt-4"}},
            },
            api_client=api_client,
        )
        assert bad_call is not None
        self.assertTrue(bad_call["result"]["isError"])

        # run_swarms_agent -> POST /api/swarms/runs
        run_resp = swarms_mcp_server.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "run_swarms_agent",
                    "arguments": {"task": "Audit architecture", "agent_name": "Architect"},
                },
            },
            api_client=api_client,
        )
        assert run_resp is not None
        self.assertFalse(run_resp["result"]["isError"])
        self.assertEqual(run_resp["result"]["structuredContent"]["status"], "queued")

        # get_swarms_run -> GET /api/swarms/runs/{run_id}
        get_resp = swarms_mcp_server.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "get_swarms_run",
                    "arguments": {"run_id": "11111111-2222-3333-4444-555555555555"},
                },
            },
            api_client=api_client,
        )
        assert get_resp is not None
        self.assertFalse(get_resp["result"]["isError"])
        self.assertEqual(get_resp["result"]["structuredContent"]["result"], "Looks clean.")

        self.assertEqual(len(self.recorded_requests), 2)
        self.assertEqual(self.recorded_requests[0]["path"], "/api/swarms/runs")
        self.assertEqual(self.recorded_requests[1]["path"], "/api/swarms/runs/11111111-2222-3333-4444-555555555555")

        # Auth error does not leak token
        bad_client = swarms_mcp_client.SwarmsApiClient(
            base_url=f"http://127.0.0.1:{self.port}",
            api_token="wrong-secret-token-xyz",
        )
        err_resp = swarms_mcp_server.handle_jsonrpc(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {"name": "get_swarms_run", "arguments": {"run_id": "11111111-2222-3333-4444-555555555555"}},
            },
            api_client=bad_client,
        )
        assert err_resp is not None
        self.assertTrue(err_resp["result"]["isError"])
        self.assertNotIn("wrong-secret-token-xyz", json.dumps(err_resp))

    def test_stdio_launcher_end_to_end_framing(self) -> None:
        launcher = REPO_ROOT / "bridges" / "mcp-outputs" / "swarms-mcp" / "run_mcp_stdio.sh"
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_swarms_run", "arguments": {"run_id": "11111111-2222-3333-4444-555555555555"}},
            },
        ]
        stdin_payload = "\n".join(json.dumps(m) for m in messages) + "\n"
        env = {
            **os.environ,
            "SYMON_API_URL": f"http://127.0.0.1:{self.port}",
            "SYMON_API_TOKEN": self.expected_token,
        }
        proc = subprocess.run(
            ["bash", str(launcher)],
            input=stdin_payload,
            text=True,
            capture_output=True,
            env=env,
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(lines), 3, f"Expected 3 JSON-RPC responses on stdout, got: {lines!r}")
        parsed = [json.loads(ln) for ln in lines]
        self.assertEqual([p["id"] for p in parsed], [1, 2, 3])
        self.assertEqual(parsed[2]["result"]["structuredContent"]["status"], "completed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
