#!/usr/bin/env python3
"""Integration tests for Customer Developer API Keys, Symon Dot, Open-Weight C++ bridge,
B2B commercial inquiries, and owner-only Mobile Ops + Antigravity IDE bridge.

All CPU-only, zero-GPU, disposable SQLite DBs, fake local C++ llama-server.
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
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_TMP = tempfile.TemporaryDirectory()
os.environ.setdefault("SYMON_AUTOLOAD", "0")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
os.environ["SYMON_DOT_SCHEDULER"] = "0"
os.environ["SYMON_AUTH_DB"] = str(Path(_TMP.name) / "auth.sqlite3")
os.environ["SYMON_BILLING_DB"] = str(Path(_TMP.name) / "billing.sqlite3")
os.environ["SYMON_DOT_DB"] = str(Path(_TMP.name) / "dots.sqlite3")
os.environ["SYMON_IDE_DB"] = str(Path(_TMP.name) / "ide.sqlite3")

from fastapi.testclient import TestClient  # noqa: E402

from engine.api.hooks.auth_hook import AuthAccessHook, SETTING_CUSTOMER_CHAT_ENABLED  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
from engine.api.hooks.dot_hook import DotHook  # noqa: E402
from engine.api.hooks.ide_hook import IdeBridgeHook  # noqa: E402
from engine.api.hooks import cpp_openweight  # noqa: E402

from engine.api import app as api_module  # noqa: E402


class _FakeOpenWeightHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/v1/models":
            body = json.dumps(
                {"object": "list", "data": [{"id": "symon-gpt-20b-MXFP4.gguf", "object": "model"}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(length).decode("utf-8"))
        if self.path != "/v1/chat/completions":
            self.send_response(404)
            self.end_headers()
            return

        if req.get("stream"):
            frames = [
                {
                    "id": "chatcmpl-fake",
                    "choices": [{"index": 0, "delta": {"reasoning_content": "secret chain "}, "finish_reason": None}],
                },
                {
                    "id": "chatcmpl-fake",
                    "choices": [{"index": 0, "delta": {"content": "Hello "}, "finish_reason": None}],
                },
                {
                    "id": "chatcmpl-fake",
                    "choices": [{"index": 0, "delta": {"content": "Symon!"}, "finish_reason": "stop"}],
                    "timings": {"prompt_n": 10, "predicted_n": 10, "predicted_per_second": 8.4},
                },
            ]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for f in frames:
                self.wfile.write(f"data: {json.dumps(f)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        body = json.dumps(
            {
                "id": "chatcmpl-fake-sync",
                "model": "symon-gpt-20b-MXFP4.gguf",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Verified Apache-2.0 CPU response."},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
                "timings": {"predicted_per_second": 8.28},
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class CustomerApiKeysDotAndIdeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            cls.fake_port = s.getsockname()[1]
        cls.server = ThreadingHTTPServer(("127.0.0.1", cls.fake_port), _FakeOpenWeightHandler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        tmp = Path(self.td.name)

        self.auth = AuthAccessHook(tmp / "auth.sqlite3")
        self.billing = BillingLedgerHook(tmp / "billing.sqlite3")
        self.dot = DotHook(tmp / "dots.sqlite3")
        self.ide = IdeBridgeHook(tmp / "ide.sqlite3", app_data_dir=tmp / "antigravity")

        self.orig = (
            api_module.auth_hook,
            api_module.billing_hook,
            api_module.dot_hook,
            api_module.ide_hook,
            api_module.CHAT_DEFAULT_BACKEND,
            os.environ.get("CPP_BASE_URL"),
        )
        api_module.auth_hook = self.auth
        api_module.billing_hook = self.billing
        api_module.dot_hook = self.dot
        api_module.ide_hook = self.ide
        api_module.CHAT_DEFAULT_BACKEND = "cpp"
        os.environ["CPP_BASE_URL"] = f"http://127.0.0.1:{self.fake_port}"

        self.client = TestClient(api_module.app)
        self.addCleanup(self.client.close)

    def tearDown(self) -> None:
        a, b, d, i, be, prev_cpp = self.orig
        api_module.auth_hook = a
        api_module.billing_hook = b
        api_module.dot_hook = d
        api_module.ide_hook = i
        api_module.CHAT_DEFAULT_BACKEND = be
        if prev_cpp is None:
            os.environ.pop("CPP_BASE_URL", None)
        else:
            os.environ["CPP_BASE_URL"] = prev_cpp

    def test_01_openweight_detection_preserves_322m_and_fake_fallbacks(self) -> None:
        self.assertFalse(cpp_openweight.should_use_openweight_chat({"data": [{"id": "symon-test-fake"}]}))
        self.assertFalse(cpp_openweight.should_use_openweight_chat({"data": [{"id": "sft_chat_322m_hf_q8_0.gguf"}]}))
        self.assertTrue(cpp_openweight.should_use_openweight_chat({"data": [{"id": "symon-gpt-20b-MXFP4.gguf"}]}))

    def test_02_customer_api_key_meters_chat_and_blocks_admin_and_ide_routes(self) -> None:
        cust_sess, cust = self.auth.register_customer("api-cust@example.test", "StrongPass!123")
        _, cust2 = self.auth.register_customer("other-cust@example.test", "StrongPass!123")
        self.billing.credit_tokens(user_id=cust["id"], email=cust["email"], tokens=20, kind="admin_grant")

        c = TestClient(api_module.app)
        c.cookies.set("symon_session", cust_sess)
        mint = c.post("/api/billing/tokens", json={"label": "CI Bot"})
        self.assertEqual(mint.status_code, 200, mint.text)
        raw_key = mint.json()["token"]["token"]
        tok_id = mint.json()["token"]["id"]
        self.assertTrue(raw_key.startswith("symon_live_"))

        listed = c.get("/api/billing/tokens")
        self.assertEqual(listed.status_code, 200)
        self.assertNotIn("token", listed.json()["tokens"][0])

        # Customer key works on /v1/chat/completions (streaming filters reasoning_content & bills 20 tokens)
        bearer_headers = {"Authorization": f"Bearer {raw_key}"}
        r_chat = self.client.post(
            "/v1/chat/completions",
            headers=bearer_headers,
            json={"messages": [{"role": "user", "content": "Hi"}], "stream": True},
        )
        self.assertEqual(r_chat.status_code, 200, r_chat.text)
        self.assertIn("Hello ", r_chat.text)
        self.assertIn("Symon!", r_chat.text)
        self.assertNotIn("secret chain", r_chat.text)
        self.assertEqual(self.billing.get_balance(cust["id"]), 0)

        # Zero balance rejects customer API key with 402
        r_empty = self.client.post(
            "/v1/chat/completions",
            headers=bearer_headers,
            json={"messages": [{"role": "user", "content": "Again"}], "stream": False},
        )
        self.assertEqual(r_empty.status_code, 402)

        # Customer key is strictly rejected on ALL admin / training / IDE endpoints
        for admin_path in (
            "/api/admin/settings",
            "/api/admin/ops/overview",
            "/api/admin/ide/status",
            "/api/admin/commercial/inquiries",
            "/api/training/overview",
        ):
            res = self.client.get(admin_path, headers=bearer_headers)
            self.assertIn(res.status_code, (401, 403), f"{admin_path} allowed customer key: {res.status_code}")

        # Other customer cannot revoke cust1's key
        other_sess, _ = self.auth.authenticate_and_create_session("other-cust@example.test", "StrongPass!123")
        c2 = TestClient(api_module.app)
        c2.cookies.set("symon_session", other_sess)
        self.assertEqual(c2.delete(f"/api/billing/tokens/{tok_id}").status_code, 404)

        # Cust1 revokes key -> immediately 401
        self.assertEqual(c.delete(f"/api/billing/tokens/{tok_id}").status_code, 200)
        self.assertEqual(
            self.client.post(
                "/v1/chat/completions",
                headers=bearer_headers,
                json={"messages": [{"role": "user", "content": "Hi"}], "stream": False},
            ).status_code,
            401,
        )

    def test_03_symon_dot_ssrf_guard_approval_gate_and_zero_token_pause(self) -> None:
        sess, cust = self.auth.register_customer("dot-cust@example.test", "StrongPass!123")
        c = TestClient(api_module.app)
        c.cookies.set("symon_session", sess)

        # SSRF protection blocks localhost/metadata URLs
        bad_task = c.post(
            "/api/dot/tasks",
            json={
                "title": "Bad probe",
                "instructions": "Probe internal service",
                "target_url": "http://127.0.0.1:9100/health",
            },
        )
        self.assertEqual(bad_task.status_code, 400)

        # 0-token balance pauses cleanly without hitting model
        paused = c.post("/api/dot/tick", json={"prompt": "Check today's notes"})
        self.assertEqual(paused.status_code, 200)
        self.assertFalse(paused.json()["ok"])
        self.assertEqual(paused.json()["status"], "paused_zero_tokens")

        # Credit tokens & queue task requesting email -> executes read-only draft + queues approval!
        self.billing.credit_tokens(user_id=cust["id"], email=cust["email"], tokens=500, kind="admin_grant")
        good_task = c.post(
            "/api/dot/tasks",
            json={
                "title": "Partner follow-up",
                "instructions": "Send email update summarizing API readiness",
            },
        )
        self.assertEqual(good_task.status_code, 200, good_task.text)
        tid = good_task.json()["task"]["id"]

        tick = c.post("/api/dot/tick", json={"task_id": tid})
        self.assertEqual(tick.status_code, 200, tick.text)
        tdata = tick.json()
        self.assertTrue(tdata["ok"])
        self.assertIsNotNone(tdata["approval"])
        self.assertEqual(tdata["approval"]["status"], "pending")
        self.assertLess(self.billing.get_balance(cust["id"]), 500)

        # Owner approves item
        appr_id = tdata["approval"]["id"]
        decided = c.post(f"/api/dot/approvals/{appr_id}/decide", json={"decision": "approve"})
        self.assertEqual(decided.status_code, 200)
        self.assertEqual(decided.json()["approval"]["status"], "approved")

    def test_04_commercial_inquiry_and_owner_ide_ops_overview(self) -> None:
        inq = self.client.post(
            "/api/commercial/inquiries",
            json={
                "name": "Morgan Lee",
                "email": "morgan@acme.example",
                "company": "Acme Mfg",
                "tier": "Private AI Appliance ($500 setup + $150/mo)",
                "notes": "Need local air-gapped CAD QA bot",
            },
        )
        self.assertEqual(inq.status_code, 200, inq.text)

        # Create synthetic brain transcript & owner session
        conv_dir = Path(self.ide.app_data_dir) / "brain" / "test-conv-123" / ".system_generated" / "logs"
        conv_dir.mkdir(parents=True, exist_ok=True)
        (conv_dir / "transcript.jsonl").write_text(
            json.dumps({"step_index": 1, "type": "USER_REQUEST", "content": "Check GPU status"}) + "\n"
            + json.dumps({"step_index": 2, "type": "PLANNER_RESPONSE", "status": "DONE", "content": "GPU 100% healthy."}) + "\n",
            encoding="utf-8",
        )

        self.auth.create_user("owner@symoneural.test", role="owner", password="OwnerPassword!123")
        own_sess, _ = self.auth.authenticate_and_create_session("owner@symoneural.test", "OwnerPassword!123")
        oc = TestClient(api_module.app)
        oc.cookies.set("symon_session", own_sess)

        ov = oc.get("/api/admin/ops/overview")
        self.assertEqual(ov.status_code, 200, ov.text)
        data = ov.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["billing"]["inquiries_count"], 1)
        self.assertEqual(data["ide"]["conversations"][0]["id"], "test-conv-123")

        msgs = oc.get("/api/admin/ide/conversations/test-conv-123/messages")
        self.assertEqual(msgs.status_code, 200)
        self.assertEqual(len(msgs.json()["messages"]), 2)
        self.assertEqual(msgs.json()["messages"][1]["text"], "GPU 100% healthy.")

        inqs = oc.get("/api/admin/commercial/inquiries")
        self.assertEqual(inqs.status_code, 200)
        self.assertEqual(inqs.json()["inquiries"][0]["email"], "morgan@acme.example")

    def test_05_ide_gui_trajectory_not_found_rolls_over_to_cli_thread(self) -> None:
        import subprocess
        from unittest.mock import patch

        conv_dir = Path(self.ide.app_data_dir) / "brain" / "gui-only-session" / ".system_generated" / "logs"
        conv_dir.mkdir(parents=True, exist_ok=True)
        (conv_dir / "transcript.jsonl").write_text(
            json.dumps({"step_index": 1, "type": "USER_REQUEST", "content": "Built SymonTV.apk"}) + "\n",
            encoding="utf-8",
        )

        seen_cmds: list[list[str]] = []

        def fake_run(cmd: list[str], _env: dict[str, str]) -> subprocess.CompletedProcess[str]:
            seen_cmds.append(cmd)
            if "--conversation" in cmd:
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=1,
                    stdout='{"status":"ERROR","error":"failed to send message: not_found: trajectory not found"}',
                    stderr="",
                )
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout=json.dumps({"conversation_id": "cli-thread-99", "status": "SUCCESS", "response": "HANDOVER_OK", "duration_seconds": 1.2}),
                stderr="",
            )

        with patch.object(self.ide, "_run_agy_subprocess", side_effect=fake_run):
            dispatched = self.ide.dispatch_prompt(prompt="Hello", conversation_id="gui-only-session", mode="accept-edits")
            import time
            deadline = time.time() + 5.0
            job = dispatched
            while time.time() < deadline:
                job = self.ide.get_job(dispatched["id"])
                if job and job["status"] not in ("running", "queued"):
                    break
                time.sleep(0.05)

        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["conversation_id"], "cli-thread-99")
        self.assertEqual(job["response_text"], "HANDOVER_OK")
        self.assertEqual(len(seen_cmds), 2)
        self.assertIn("Built SymonTV.apk", seen_cmds[1][seen_cmds[1].index("-p") + 1])

    def test_06_ide_attachment_upload_dispatch_download_delete_and_rbac(self) -> None:
        import base64
        import subprocess
        from unittest.mock import patch

        # Customer must be rejected from IDE attachment routes
        cust = self.auth.create_user("att_cust@symoneural.test", role="member", password="CustPassword!123")
        cust_sess, _ = self.auth.authenticate_and_create_session("att_cust@symoneural.test", "CustPassword!123")
        cc = TestClient(api_module.app)
        cc.cookies.set("symon_session", cust_sess)
        payload_b64 = base64.b64encode(b"\x89PNG\r\n\x1a\nfake-png-bytes").decode("ascii")
        forbidden = cc.post(
            "/api/admin/ide/attachments",
            json={"filename": "screen.png", "mime_type": "image/png", "data_base64": payload_b64},
        )
        self.assertEqual(forbidden.status_code, 403)

        # Owner uploads attachment (including data-URL prefix handling)
        self.auth.create_user("owner2@symoneural.test", role="owner", password="OwnerPassword!123")
        own_sess, _ = self.auth.authenticate_and_create_session("owner2@symoneural.test", "OwnerPassword!123")
        oc = TestClient(api_module.app)
        oc.cookies.set("symon_session", own_sess)

        up = oc.post(
            "/api/admin/ide/attachments",
            json={
                "filename": "../../weird path/screenshot 1.png",
                "mime_type": "image/png",
                "data_base64": f"data:image/png;base64,{payload_b64}",
            },
        )
        self.assertEqual(up.status_code, 200, up.text)
        att = up.json()["attachment"]
        self.assertTrue(att["id"].startswith("att_"))
        self.assertEqual(att["filename"], "screenshot_1.png")
        self.assertTrue(Path(att["abs_path"]).is_file())

        dl = oc.get(f"/api/admin/ide/attachments/{att['id']}/download")
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.content, b"\x89PNG\r\n\x1a\nfake-png-bytes")

        captured: list[list[str]] = []

        def fake_attach_run(cmd: list[str], _env: dict[str, str]) -> subprocess.CompletedProcess[str]:
            captured.append(cmd)
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout=json.dumps({"conversation_id": "att-conv-1", "status": "SUCCESS", "response": "ATTACHMENT_SEEN_OK", "duration_seconds": 0.4}),
                stderr="",
            )

        with patch.object(self.ide, "_run_agy_subprocess", side_effect=fake_attach_run):
            disp = oc.post(
                "/api/admin/ide/dispatch",
                json={"prompt": "", "conversation_id": "", "mode": "accept-edits", "attachment_ids": [att["id"]]},
            )
            self.assertEqual(disp.status_code, 200, disp.text)
            job_id = disp.json()["job"]["id"]
            import time
            deadline = time.time() + 5.0
            job_data = disp.json()["job"]
            while time.time() < deadline:
                jr = oc.get(f"/api/admin/ide/jobs/{job_id}")
                self.assertEqual(jr.status_code, 200)
                job_data = jr.json()["job"]
                if job_data["status"] not in ("running", "queued"):
                    break
                time.sleep(0.05)

        self.assertEqual(job_data["status"], "completed")
        self.assertEqual(job_data["response_text"], "ATTACHMENT_SEEN_OK")
        self.assertEqual(job_data["attachments"][0]["id"], att["id"])
        self.assertIn(att["abs_path"], captured[0][captured[0].index("-p") + 1])

        st = oc.get("/api/admin/ide/status")
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.json()["attachments"][0]["id"], att["id"])

        deleted = oc.delete(f"/api/admin/ide/attachments/{att['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(Path(att["abs_path"]).exists())

    def test_07_ide_audit_filters_subagents_blocks_concurrent_dispatch_and_flags_denied_actions(self) -> None:
        import subprocess
        import threading
        import time
        from unittest.mock import patch

        # Create a main CLI transcript AND an internal SYSTEM subagent child transcript
        main_dir = Path(self.ide.cli_app_data_dir) / "brain" / "cli-main-001" / ".system_generated" / "logs"
        sub_dir = Path(self.ide.cli_app_data_dir) / "brain" / "cli-subagent-999" / ".system_generated" / "logs"
        main_dir.mkdir(parents=True, exist_ok=True)
        sub_dir.mkdir(parents=True, exist_ok=True)
        (main_dir / "transcript.jsonl").write_text(
            json.dumps({"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "Hello"}) + "\n",
            encoding="utf-8",
        )
        (sub_dir / "transcript.jsonl").write_text(
            json.dumps({"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": "Subagent task"}) + "\n",
            encoding="utf-8",
        )

        convs = self.ide.list_brain_conversations(limit=15)
        conv_ids = [c["id"] for c in convs]
        self.assertIn("cli-main-001", conv_ids)
        self.assertNotIn("cli-subagent-999", conv_ids)

        self.auth.create_user("owner3@symoneural.test", role="owner", password="OwnerPassword!123")
        own_sess, _ = self.auth.authenticate_and_create_session("owner3@symoneural.test", "OwnerPassword!123")
        oc = TestClient(api_module.app)
        oc.cookies.set("symon_session", own_sess)

        # Direct dispatch into an internal subagent thread must be rejected
        sub_reject = oc.post(
            "/api/admin/ide/dispatch",
            json={"prompt": "Audit setup", "conversation_id": "cli-subagent-999", "mode": "auto"},
        )
        self.assertEqual(sub_reject.status_code, 400)

        # Hold first dispatch open to prove second concurrent dispatch returns 409 Conflict
        started = threading.Event()
        release = threading.Event()

        def blocking_run(cmd: list[str], _env: dict[str, str]) -> subprocess.CompletedProcess[str]:
            started.set()
            release.wait(timeout=5.0)
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout=json.dumps(
                    {
                        "conversation_id": "cli-main-001",
                        "status": "SUCCESS",
                        "response": "",
                        "denied_actions": [{"action": "command", "display_name": "Bash"}],
                    }
                ),
                stderr="",
            )

        with patch.object(self.ide, "_run_agy_subprocess", side_effect=blocking_run):
            first = oc.post(
                "/api/admin/ide/dispatch",
                json={"prompt": "Run audit", "conversation_id": "cli-main-001", "mode": "accept-edits"},
            )
            self.assertEqual(first.status_code, 200, first.text)
            self.assertTrue(started.wait(timeout=3.0))
            job_id = first.json()["job"]["id"]

            lock_view = oc.get("/api/admin/ide/status").json()["workspace_lock"]
            self.assertTrue(lock_view["locked"])
            self.assertEqual(lock_view["active_job_id"], job_id)

            second = oc.post(
                "/api/admin/ide/dispatch",
                json={"prompt": "Second parallel task", "conversation_id": "cli-main-001", "mode": "auto"},
            )
            self.assertEqual(second.status_code, 409)
            release.set()

            deadline = time.time() + 5.0
            final_job = first.json()["job"]
            while time.time() < deadline:
                final_job = oc.get(f"/api/admin/ide/jobs/{job_id}").json()["job"]
                if final_job["status"] not in ("running", "queued"):
                    break
                time.sleep(0.05)

        self.assertEqual(final_job["status"], "blocked_permissions")
        self.assertIn("Bash", final_job["error_text"])
        self.assertFalse(oc.get("/api/admin/ide/status").json()["workspace_lock"]["locked"])

    def test_08_ops_overview_includes_mobile_telemetry_vram_and_specs(self) -> None:
        from unittest.mock import patch

        self.auth.create_user("owner8@symoneural.test", role="owner", password="OwnerPassword!123")
        own_sess, _ = self.auth.authenticate_and_create_session("owner8@symoneural.test", "OwnerPassword!123")
        oc = TestClient(api_module.app)
        oc.cookies.set("symon_session", own_sess)

        fake_gpu = {
            "available": True,
            "name": "NVIDIA GeForce RTX 5070 Ti",
            "gpu_name": "NVIDIA GeForce RTX 5070 Ti",
            "utilization_pct": 98.0,
            "gpu_util_pct": 98.0,
            "memory_used_mb": 14336.0,
            "vram_used_mb": 14336.0,
            "memory_total_mb": 16303.0,
            "vram_total_mb": 16303.0,
            "temperature_c": 74.0,
            "temp_c": 74.0,
            "power_draw_w": 285.4,
            "power_w": 285.4,
            "driver_version": "615.71.10",
            "cuda_version": "13.2",
        }
        fake_host = {
            "ram_used_gb": 80.2,
            "ram_total_gb": 94.1,
            "ram_available_gb": 13.9,
            "cpu_percent": 24.5,
            "cpu_load_pct": 24.5,
            "cpu_model": "Intel Core i9-10900KF",
            "cpu_cores": 20,
        }
        with patch.object(api_module, "gpu_telemetry", return_value=fake_gpu), patch.object(
            api_module, "host_compute_telemetry", return_value=fake_host
        ):
            ov = oc.get("/api/admin/ops/overview")
        self.assertEqual(ov.status_code, 200, ov.text)
        data = ov.json()
        self.assertEqual(data["gpu"]["name"], "NVIDIA GeForce RTX 5070 Ti")
        self.assertEqual(data["gpu"]["memory_used_mb"], 14336.0)
        self.assertEqual(data["gpu"]["memory_total_mb"], 16303.0)
        self.assertEqual(data["gpu"]["power_draw_w"], 285.4)
        self.assertEqual(data["host"]["ram_available_gb"], 13.9)
        self.assertEqual(data["host"]["cpu_percent"], 24.5)
        self.assertIn("backend", data["active_chat_model"])
        self.assertIn("label", data["active_chat_model"])

        from engine.api.hooks.telemetry_hook import _attach_mobile_gpu_aliases, host_compute_telemetry

        synced = _attach_mobile_gpu_aliases(
            {
                "cuda_available": True,
                "gpu_name": "RTX 5070 Ti",
                "gpu_util_pct": 91.0,
                "vram_used_mb": 14000.0,
                "vram_total_mb": 16303.0,
                "temp_c": 72.0,
                "power_w": 270.0,
            }
        )
        self.assertTrue(synced["available"])
        self.assertEqual(synced["name"], "RTX 5070 Ti")
        self.assertEqual(synced["memory_used_mb"], 14000.0)
        self.assertEqual(synced["memory_total_mb"], 16303.0)
        self.assertEqual(synced["temperature_c"], 72.0)
        self.assertEqual(synced["power_draw_w"], 270.0)

        live_host = host_compute_telemetry()
        self.assertIn("ram_available_gb", live_host)
        self.assertIn("cpu_percent", live_host)


if __name__ == "__main__":
    unittest.main(verbosity=2)
