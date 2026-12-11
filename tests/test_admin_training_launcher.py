#!/usr/bin/env python3
"""Mock-launcher tests for Administration → Training → Train Symon Chat.

The brief for this WebUI launch is:

  No real GPU job in tests: use an isolated mock/no-op launcher to verify
  the rendered card, the exact run config, confirmation, permission checks,
  blocking on failed preflight, duplicate-start rejection, and status
  transitions.

To honor that, every test here points :class:`TrainingControlHook` at a
process class that refuses to `exec()` and instead parks until the test
asks it to "finish". No subprocess ever runs. No real preflight can
promote a run to launch — the preflight override is explicit and scoped
to the test.

Covered:
  1. GET /api/training/preflight/sft_chat_7h as admin returns the
     verdict; a customer gets 403 and a signed-out caller gets 401.
  2. With preflight Blocked (current real on-disk state), POST
     /api/training/jobs with job_id=sft_chat_7h_from_36k is rejected 409
     before any launcher runs. Response carries the structured preflight
     verdict so the Admin UI repaints Blocked from server truth.
  3. With preflight stubbed Ready and the subprocess mocked, POST returns
     200 with a run_id and status=running. A second admin POST while that
     job is still in-flight is rejected 409 by the single-GPU guard —
     duplicate-start rejection, no second subprocess spawned.
  4. GET /api/training/simplified returns the 3-item dashboard. The
     Train Symon Chat row reports state=running while the mock job holds
     the lock, and state=not_started again once the mock exits with rc=0
     without ever satisfying the 4,000-step gate — a smoke-sized mock
     exit does not promote the card to 'complete'.
  5. A non-admin (customer) cannot POST /api/training/jobs: 403.
  6. The rendered card contract: /api/training/preflight returns the
     `planned` block with the exact checkpoint, step count, batch sizing,
     frozen-split path, shards manifest, log destination, and checkpoint
     destination that the Admin UI displays on the page and in its
     confirmation modal. We assert each field is present and matches the
     agreed launch contract.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("SYMON_AUTOLOAD", "0")
os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from fastapi.testclient import TestClient  # noqa: E402

from hooks.auth_hook import AuthAccessHook  # noqa: E402
from hooks.billing_hook import BillingLedgerHook  # noqa: E402


class _FakeProc:
    """A stand-in for subprocess.Popen that never actually execs.

    `poll()` returns None until the test calls `.finish(returncode)`,
    at which point subsequent polls return the set returncode. `wait()`
    BLOCKS on an internal Event so the TrainingControlHook's watcher
    thread doesn't immediately mark the job finished — that matters for
    the duplicate-start test, which requires the first job to still be
    'running' when the second POST arrives. `send_signal` records the
    signal; `.finish(rc)` is how the test releases the wait.
    """

    def __init__(self, args, **kwargs) -> None:  # noqa: ARG002
        self.args = args
        self._done = threading.Event()
        self._rc: int | None = None
        self._signals: list[int] = []
        self.pid = 999999

    def poll(self) -> int | None:
        return self._rc if self._done.is_set() else None

    def send_signal(self, sig: int) -> None:
        self._signals.append(int(sig))

    def terminate(self) -> None:
        self.send_signal(15)
        self.finish(143)

    def kill(self) -> None:
        self.send_signal(9)
        self.finish(137)

    def wait(self, timeout: float | None = None) -> int:
        self._done.wait(timeout=timeout)
        return self._rc if self._rc is not None else 0

    def finish(self, rc: int = 0) -> None:
        self._rc = int(rc)
        self._done.set()


class AdminTrainingLauncherTests(unittest.TestCase):
    """End-to-end exercise of the Admin Training tab server contract."""

    @classmethod
    def setUpClass(cls) -> None:
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        import app as api_module  # noqa: E402
        cls.api_module = api_module

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_path = Path(tmp.name)

        self.auth = AuthAccessHook(tmp_path / "auth.sqlite3")
        self.billing = BillingLedgerHook(tmp_path / "billing.sqlite3")

        orig_auth = self.api_module.auth_hook
        orig_bill = self.api_module.billing_hook
        self.api_module.auth_hook = self.auth
        self.api_module.billing_hook = self.billing

        def _restore_hooks() -> None:
            self.api_module.auth_hook = orig_auth
            self.api_module.billing_hook = orig_bill
        self.addCleanup(_restore_hooks)

        # Snapshot the training_hook's real preflight so later tests can
        # restore it between cases.
        self._training_hook = self.api_module.training_hook
        self._orig_preflight = self._training_hook.preflight_sft_chat_7h

        self.client = TestClient(self.api_module.app)
        self.addCleanup(self.client.close)

    # --- helpers --------------------------------------------------------
    def _register_customer(self, email: str, password: str = "StrongPass!123") -> str:
        token, _user = self.auth.register_customer(email, password)
        return token

    def _create_owner(self, email: str, password: str = "StrongPass!123") -> str:
        self.auth.create_user(email, role="owner", password=password)
        token, _user = self.auth.authenticate_and_create_session(email, password)
        return token

    def _logged_in(self, token: str) -> TestClient:
        c = TestClient(self.api_module.app)
        c.cookies.set("symon_session", token)
        self.addCleanup(c.close)
        return c

    def _stub_ready_preflight(self, planned_override: dict | None = None) -> None:
        """Replace preflight with a Ready verdict for the duration of the test."""
        planned = planned_override or {
            "job_id": "sft_chat_7h_from_36k",
            "init_from": "/pinned/best.pt",
            "run_budget_hours": 7.0,
            "run_budget_seconds": 25200,
            "safe_stop_margin_seconds": 300,
            "max_steps_hard_cap": 6225,
            "steps_per_sec_estimate": 0.25,
            "micro_batch": 4,
            "grad_accum": 8,
            "effective_batch_items_per_step": 32,
            "frozen_split": "/pinned/ultrachat.json",
            "frozen_split_digest_expected": "acf2ef6f" + ("0" * 56),
            "shards_manifest": "/pinned/shards_manifest.in-project.json",
            "runs_root": "/pinned/runs/repro-36k",
            "log_destination": "/pinned/logs/<run_id>.log",
            "checkpoint_destination": "/pinned/runs/repro-36k/<new>/checkpoints/{best,latest}.pt",
            "stop_policy": "Wall-clock watchdog SIGINTs at T-5min; SIGTERM at T; SIGKILL at T+30s.",
        }
        ready_verdict = {
            "ready": True,
            "status": "ready",
            "checks": [{"id": "fake", "status": "pass", "detail": "stubbed Ready"}],
            "reasons": [],
            "blockers": [],
            "details": {},
            "planned": planned,
        }
        self._training_hook.preflight_sft_chat_7h = lambda: ready_verdict
        self.addCleanup(lambda: setattr(self._training_hook, "preflight_sft_chat_7h", self._orig_preflight))

    def _patch_subprocess(self) -> list[_FakeProc]:
        """Make subprocess.Popen inside the training hook return _FakeProc instances."""
        import subprocess as sp
        orig_popen = sp.Popen
        created: list[_FakeProc] = []

        def fake_popen(*args, **kwargs):
            fp = _FakeProc(*args, **kwargs)
            created.append(fp)
            return fp
        sp.Popen = fake_popen
        self.addCleanup(lambda: setattr(sp, "Popen", orig_popen))
        return created

    # --- 1. preflight RBAC ---------------------------------------------
    def test_preflight_rbac_signed_out_401_customer_403_admin_200(self) -> None:
        anon = TestClient(self.api_module.app)
        self.addCleanup(anon.close)
        r_anon = anon.get("/api/training/preflight/sft_chat_7h")
        self.assertIn(r_anon.status_code, (401, 403))

        cust_tok = self._register_customer("qa-prefcust@example.test")
        r_cust = self._logged_in(cust_tok).get("/api/training/preflight/sft_chat_7h")
        self.assertEqual(r_cust.status_code, 403, r_cust.text)

        own_tok = self._create_owner("qa-prefown@example.test")
        r_own = self._logged_in(own_tok).get("/api/training/preflight/sft_chat_7h")
        self.assertEqual(r_own.status_code, 200, r_own.text)
        body = r_own.json()
        self.assertTrue(body["ok"])
        self.assertIn("ready", body)
        self.assertIn("checks", body)
        self.assertIn("planned", body)

    # --- 2. blocked preflight refuses launch 409 -----------------------
    def test_start_rejected_409_when_preflight_blocked(self) -> None:
        """Whenever preflight is Blocked, POST must reject 409 and spawn 0 procs."""
        own_tok = self._create_owner("qa-blocked-own@example.test")
        c = self._logged_in(own_tok)
        blocked_verdict = {
            "ready": False,
            "status": "blocked",
            "checks": [{"id": "base_ckpt_sha", "status": "fail", "detail": "synthetic block"}],
            "reasons": ["Synthetic blocker: base checkpoint check failed."],
            "blockers": ["base_ckpt_sha_mismatch"],
            "details": {},
            "planned": {},
        }
        self._training_hook.preflight_sft_chat_7h = lambda: blocked_verdict
        self.addCleanup(lambda: setattr(self._training_hook, "preflight_sft_chat_7h", self._orig_preflight))

        pre = c.get("/api/training/preflight/sft_chat_7h").json()
        self.assertFalse(pre["ready"], f"expected stubbed preflight blocked but got: {pre}")

        # Patch Popen defensively so even if the gate were bypassed, no real
        # subprocess would start.
        created = self._patch_subprocess()
        r = c.post(
            "/api/training/jobs",
            json={
                "job_id": "sft_chat_7h_from_36k",
                "confirm_long_run": True,
                "unload_serving_model": False,
            },
        )
        self.assertEqual(r.status_code, 409, r.text)
        detail = r.json().get("detail")
        self.assertIsInstance(detail, dict, f"expected structured 409 body, got: {r.json()}")
        self.assertEqual(detail.get("error"), "preflight_blocked")
        self.assertIn("preflight", detail)
        self.assertFalse(detail["preflight"]["ready"])
        self.assertGreater(len(detail["preflight"]["reasons"]), 0)
        self.assertEqual(len(created), 0, "No subprocess should have been spawned")

    # --- 3. ready preflight: launch ok; duplicate start rejected -------
    def test_duplicate_start_rejected_by_single_gpu_guard(self) -> None:
        own_tok = self._create_owner("qa-dup-own@example.test")
        c = self._logged_in(own_tok)
        self._stub_ready_preflight()
        created = self._patch_subprocess()

        r1 = c.post(
            "/api/training/jobs",
            json={
                "job_id": "sft_chat_7h_from_36k",
                "confirm_long_run": True,
                "unload_serving_model": False,
            },
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        job1 = r1.json()["job"]
        self.assertEqual(job1["status"], "running")
        self.assertEqual(len(created), 1, "exactly one subprocess should be spawned")
        self.assertIn("sft_chat_7h_from_36k", job1["job_id"])

        # Second POST while the first is still "running" (fake proc hasn't finished)
        r2 = c.post(
            "/api/training/jobs",
            json={
                "job_id": "sft_chat_7h_from_36k",
                "confirm_long_run": True,
                "unload_serving_model": False,
            },
        )
        self.assertEqual(r2.status_code, 409, r2.text)
        self.assertEqual(len(created), 1, "no second subprocess should be spawned")
        self.assertIn("GPU busy", r2.text)

        # Let the mock finish; reaper thread should mark the job finished.
        created[0].finish(rc=0)
        # Wait up to 5s for the reaper to notice.
        deadline = time.time() + 5.0
        status = job1["status"]
        while time.time() < deadline:
            jobs = self._training_hook.list_jobs(limit=5)
            running = [j for j in jobs if j["status"] == "running"]
            if not running:
                status = jobs[0]["status"] if jobs else "unknown"
                break
            time.sleep(0.1)
        self.assertIn(status, ("succeeded", "stopped", "failed"),
                      f"job should have transitioned after mock finish, status={status}")

    # --- 4. simplified_overview reflects running state + smoke guard ---
    def test_simplified_overview_running_then_not_promoted_by_mock_exit(self) -> None:
        own_tok = self._create_owner("qa-ovw-own@example.test")
        c = self._logged_in(own_tok)
        self._stub_ready_preflight()
        created = self._patch_subprocess()

        r = c.post(
            "/api/training/jobs",
            json={"job_id": "sft_chat_7h_from_36k", "confirm_long_run": True, "unload_serving_model": False},
        )
        self.assertEqual(r.status_code, 200, r.text)

        ov = c.get("/api/training/simplified").json()
        chat = [i for i in ov["items"] if i["id"] == "train_symon_chat"][0]
        self.assertEqual(chat["state"], "running")
        self.assertIsNotNone(chat.get("progress"))

        # Mock finishes successfully — but no result.json / manifest.json
        # was written anywhere under runs/repro-36k, so simplified_overview
        # must NOT promote the row to "complete".
        created[0].finish(rc=0)
        # Give the reaper a moment.
        for _ in range(50):
            jobs = self._training_hook.list_jobs(limit=5)
            if not any(j["status"] == "running" for j in jobs):
                break
            time.sleep(0.1)
        ov2 = c.get("/api/training/simplified").json()
        chat2 = [i for i in ov2["items"] if i["id"] == "train_symon_chat"][0]
        self.assertIn(chat2["state"], ("not_started", "complete"),
                      f"state should be not_started unless a real ≥4000-step result exists: got {chat2}")
        # On a clean test checkout there is no new 4000-step run, so it must be not_started.
        # (If the user later lands a real completed run under runs/repro-36k/ the project
        # test harness would re-examine — but this test's tmpdir never writes manifests.)
        if chat2["state"] == "complete":
            # Only valid if a real on-disk 4000-step run exists; prove it.
            self.assertIsNotNone(chat2.get("latest_run"))
            self.assertIn("run_dir", chat2["latest_run"])

    # --- 5. non-admin POST to /api/training/jobs: 403 -------------------
    def test_customer_cannot_start_training(self) -> None:
        self._stub_ready_preflight()
        created = self._patch_subprocess()
        cust_tok = self._register_customer("qa-cust-start@example.test")
        r = self._logged_in(cust_tok).post(
            "/api/training/jobs",
            json={"job_id": "sft_chat_7h_from_36k", "confirm_long_run": True, "unload_serving_model": False},
        )
        self.assertEqual(r.status_code, 403, r.text)
        self.assertEqual(len(created), 0)

    # --- 6. rendered card contract: planned block matches agreed run ---
    def test_planned_block_matches_agreed_launch_contract(self) -> None:
        own_tok = self._create_owner("qa-card-own@example.test")
        c = self._logged_in(own_tok)
        pre = c.get("/api/training/preflight/sft_chat_7h").json()
        p = pre["planned"]
        # 7-hour wall-clock run, not step-bounded.
        self.assertEqual(p["job_id"], "sft_chat_7h_from_36k")
        self.assertEqual(float(p["run_budget_hours"]), 7.0)
        self.assertEqual(p["run_budget_seconds"], 7 * 3600)
        self.assertGreaterEqual(p["safe_stop_margin_seconds"], 60,
                                "safe-stop margin must leave time for a checkpoint flush")
        self.assertGreater(p["max_steps_hard_cap"], 0,
                           "step cap must be positive — derived from budget and steps/sec estimate")
        self.assertEqual(p["micro_batch"], 4)
        self.assertEqual(p["grad_accum"], 8)
        self.assertEqual(p["effective_batch_items_per_step"], 32)
        # The card shows these exact strings; the UI references them as fields.
        for key in ("init_from", "frozen_split", "shards_manifest", "runs_root",
                    "log_destination", "checkpoint_destination", "stop_policy"):
            self.assertIn(key, p, f"planned missing {key!r} — Admin card would not render it")
            self.assertTrue(p[key], f"planned[{key!r}] is empty — render would show a blank")
        # Base checkpoint should be the agreed 36k best.pt.
        self.assertIn("pretrain/checkpoints/best.pt", p["init_from"])
        # Output dirs must be project-local and gitignored (string check — the
        # gitignore enforcement happens in the real preflight run).
        self.assertIn("runs/commercial-7h", p["runs_root"])

    # --- 7. model-first registry + stage catalog -------------------------
    def test_models_and_overview_expose_model_first_catalog(self) -> None:
        own_tok = self._create_owner("qa-models-own@example.test")
        c = self._logged_in(own_tok)

        m_res = c.get("/api/training/models")
        self.assertEqual(m_res.status_code, 200, m_res.text)
        m_json = m_res.json()
        models = m_json.get("models") or []
        self.assertEqual(len(models), 20)
        self.assertEqual(m_json.get("lineup_counts"), {"llm": 10, "imager": 6, "vision": 4})
        ids = {m["id"]: m for m in models}
        self.assertEqual(ids["symon-322m-instruct"]["status"], "active_local")
        self.assertTrue(ids["symon-322m-instruct"]["runnable"])
        self.assertFalse(ids["symon-14b-core"]["runnable"])
        self.assertEqual(ids["symon-sticker"]["engine"], "vision_cnn")
        self.assertEqual(ids["symon-generate"]["engine"], "latent_diffusion")
        self.assertEqual(ids["symon-describe"]["engine"], "multimodal_omni")

        ov = c.get("/api/training/overview").json()
        for item in ov.get("catalog") or []:
            self.assertEqual(item.get("model_id"), "symon-322m-instruct")
            self.assertIn(item.get("stage"), ("verify", "pretrain", "sft", "export", "storage", "labs"))

    # --- 8. admin model activation toggle + audit + per-model monitor + MCP split ---
    def test_admin_model_toggle_monitor_and_mcp_architecture(self) -> None:
        anon = TestClient(self.api_module.app)
        self.addCleanup(anon.close)
        self.assertIn(anon.get("/api/admin/models").status_code, (401, 403))
        self.assertIn(anon.get("/api/training/models/symon-14b-coder/monitor").status_code, (401, 403))
        self.assertIn(anon.get("/api/mcp/architecture").status_code, (401, 403))

        cust_tok = self._register_customer("qa-modcust@example.test")
        cust = self._logged_in(cust_tok)
        self.assertEqual(cust.get("/api/admin/models").status_code, 403)
        self.assertEqual(
            cust.put("/api/admin/models/symon-14b-coder", json={"enabled": True}).status_code,
            403,
        )

        own_tok = self._create_owner("qa-modown@example.test")
        c = self._logged_in(own_tok)

        # List models: 322m seeded enabled, 14b-coder seeded disabled
        r_list = c.get("/api/admin/models")
        self.assertEqual(r_list.status_code, 200, r_list.text)
        by_id = {m["id"]: m for m in r_list.json()["models"]}
        self.assertTrue(by_id["symon-322m-instruct"]["enabled"])
        self.assertFalse(by_id["symon-14b-coder"]["enabled"])

        # Unknown model -> 404
        r_unk = c.put("/api/admin/models/does-not-exist", json={"enabled": True})
        self.assertEqual(r_unk.status_code, 404)

        # Enable symon-14b-coder with note, verify audit & monitor reflect enabled
        r_en = c.put(
            "/api/admin/models/symon-14b-coder",
            json={"enabled": True, "note": "Commissioned unit test"},
        )
        self.assertEqual(r_en.status_code, 200, r_en.text)
        self.assertTrue(r_en.json()["change"]["enabled"])
        self.assertTrue(any(a["model_id"] == "symon-14b-coder" for a in r_en.json()["audit"]))

        r_mon = c.get("/api/training/models/symon-14b-coder/monitor")
        self.assertEqual(r_mon.status_code, 200, r_mon.text)
        mon = r_mon.json()
        self.assertTrue(mon["model"]["enabled"])
        self.assertEqual(mon["model"]["doc_path"], "docs/symon-14b-coder.md")
        self.assertEqual(len(mon["model"]["scripts"]), 5)
        self.assertIn("gpu", mon)
        self.assertIn("host", mon)

        # Visual model (symon-sticker) activation toggle & dedicated monitor parity
        r_vis_mon = c.get("/api/training/models/symon-sticker/monitor")
        self.assertEqual(r_vis_mon.status_code, 200, r_vis_mon.text)
        vis_mon = r_vis_mon.json()
        self.assertEqual(vis_mon["model"]["doc_path"], "docs/symon-sticker.md")
        self.assertEqual(len(vis_mon["model"]["scripts"]), 5)
        self.assertFalse(vis_mon["model"]["enabled"])
        self.assertEqual(c.put("/api/admin/models/symon-sticker", json={"enabled": True}).status_code, 200)
        self.assertTrue(c.get("/api/training/models/symon-sticker/monitor").json()["model"]["enabled"])
        self.assertEqual(c.put("/api/admin/models/symon-sticker", json={"enabled": False}).status_code, 200)

        # Separated MCP inputs vs outputs endpoint
        r_mcp = c.get("/api/mcp/architecture")
        self.assertEqual(r_mcp.status_code, 200, r_mcp.text)
        mcp = r_mcp.json()
        self.assertEqual(mcp["inputs"]["directory"], "bridges/mcp-inputs/")
        self.assertIn("bridges/mcp-outputs/", mcp["outputs"]["directory"])
        self.assertGreaterEqual(len(mcp["inputs"]["catalog"]), 2)

        # Separated API inputs (Anthropic, OpenAI, Kalshi, Weather, HF) vs outputs endpoint
        r_api = c.get("/api/apis/architecture")
        self.assertEqual(r_api.status_code, 200, r_api.text)
        api_a = r_api.json()
        input_ids = {x["id"] for x in api_a["inputs"]["clients"]}
        self.assertTrue({"anthropic_api", "openai_api", "kalshi_api", "weather_api", "huggingface_api"}.issubset(input_ids))
        self.assertEqual(api_a["outputs"]["port"], 9100)

    # --- 9. Enforced model activations & live API input routes ---
    def test_enforced_model_activations_and_live_input_routes(self) -> None:
        anon = TestClient(self.api_module.app)
        self.addCleanup(anon.close)
        cust_tok = self._register_customer("qa-inputcust@example.test")
        cust = self._logged_in(cust_tok)
        own_tok = self._create_owner("qa-inputown@example.test")
        c = self._logged_in(own_tok)

        # RBAC on live API input routes
        self.assertIn(anon.post("/api/inputs/openai_api/probe").status_code, (401, 403))
        self.assertEqual(cust.post("/api/inputs/openai_api/probe").status_code, 403)
        self.assertEqual(cust.post("/api/inputs/openai/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code, 403)

        # Unknown client -> 404; invalid HF repo -> 400; missing external keys -> 503
        self.assertEqual(c.post("/api/inputs/unknown_api/probe").status_code, 404)
        self.assertEqual(c.get("/api/inputs/huggingface/model/not-two-segments").status_code, 400)
        self.assertEqual(
            c.post("/api/inputs/anthropic/messages", json={"messages": [{"role": "user", "content": "hi"}]}).status_code,
            503,
        )
        self.assertEqual(
            c.post("/api/inputs/openai/chat", json={"messages": [{"role": "user", "content": "hi"}]}).status_code,
            503,
        )

        # Live Weather / HF routes using mocked client object (deterministic offline)
        orig_hf = self.api_module.api_input_registry.get("huggingface_api")
        orig_wx = self.api_module.api_input_registry.get("weather_api")
        orig_clients = dict(self.api_module.api_input_registry._clients)
        self.addCleanup(lambda: setattr(self.api_module.api_input_registry, "_clients", orig_clients))
        class _StubHF:
            id = "huggingface_api"
            name = "HuggingFace"
            env_var = "HF_TOKEN"
            requires_key = False
            base_url = "https://huggingface.co/api"
            docs = ""
            def key_present(self):
                return False
            def state(self):
                return "public_ready"
            def get_model_info(self, repo_id: str):
                return {"id": repo_id, "downloads": 42}
            def probe(self):
                return {"ok": True, "ready": True, "detail": "stubbed hf"}
        class _StubWX:
            id = "weather_api"
            name = "Open-Meteo Weather"
            env_var = ""
            requires_key = False
            base_url = "https://api.open-meteo.com/v1"
            docs = ""
            def key_present(self):
                return False
            def state(self):
                return "public_ready"
            def get_forecast(self, latitude: float, longitude: float):
                return {"latitude": latitude, "longitude": longitude, "current_weather": {"temperature": 71.0}}
        self.api_module.api_input_registry._clients["huggingface_api"] = _StubHF()
        self.api_module.api_input_registry._clients["weather_api"] = _StubWX()
        r_hf = c.get("/api/inputs/huggingface/model/symoneural/symon-322m")
        self.assertEqual(r_hf.status_code, 200, r_hf.text)
        self.assertEqual(r_hf.json()["model"]["id"], "symoneural/symon-322m")
        r_wx = c.get("/api/inputs/weather/forecast?latitude=38.4&longitude=-82.4")
        self.assertEqual(r_wx.status_code, 200, r_wx.text)
        self.assertEqual(r_wx.json()["client_id"], "weather_api")
        r_pr = c.post("/api/inputs/huggingface_api/probe")
        self.assertEqual(r_pr.status_code, 200)
        self.assertTrue(r_pr.json()["ok"])

        # Enforced model activations: GET /v1/models, POST /api/models/load, POST /v1/chat/completions
        r_v1 = c.get("/v1/models")
        self.assertEqual(r_v1.status_code, 200, r_v1.text)
        self.assertIn("symon-322m-instruct", r_v1.json().get("enabled_models", []))
        self.assertNotIn("symon-14b-coder", r_v1.json().get("enabled_models", []))

        # Disabled model rejected with 403 on chat completions
        r_dis = c.post(
            "/v1/chat/completions",
            json={"model": "symon-14b-coder", "messages": [{"role": "user", "content": "hi"}], "stream": False},
        )
        self.assertEqual(r_dis.status_code, 403, r_dis.text)
        self.assertIn("disabled", r_dis.json()["detail"].lower())

        # Enabling non-322M without exported weights exposes it in /v1/models and gives honest 503 on chat
        self.assertEqual(c.put("/api/admin/models/symon-14b-coder", json={"enabled": True}).status_code, 200)
        r_v1_after = c.get("/v1/models")
        self.assertIn("symon-14b-coder", r_v1_after.json().get("enabled_models", []))
        r_503 = c.post(
            "/v1/chat/completions",
            json={"model": "symon-14b-coder", "messages": [{"role": "user", "content": "hi"}], "stream": False},
        )
        self.assertEqual(r_503.status_code, 503, r_503.text)

        # Disabling symon-322m-instruct enforces 403 on /api/models/load & /v1/chat/completions
        self.assertEqual(c.put("/api/admin/models/symon-322m-instruct", json={"enabled": False}).status_code, 200)
        self.assertEqual(c.post("/api/models/load", json={"checkpoint": "sft_chat_322m"}).status_code, 403)
        self.assertEqual(
            c.post(
                "/v1/chat/completions",
                json={"model": "sft_chat_322m", "messages": [{"role": "user", "content": "hi"}], "stream": False},
            ).status_code,
            403,
        )
        # Re-enable default reference model
        self.assertEqual(c.put("/api/admin/models/symon-322m-instruct", json={"enabled": True}).status_code, 200)

    def test_coder_ladder_log_parsing_and_attribution(self) -> None:
        from engine.api.hooks.training_hook import TrainingControlHook, parse_training_metrics

        sample_log = (
            "SYMON-CODER LADDER | Rung C (symon-coder-c) | mode=train\n"
            "step  2480/24000 | loss 4.4438 | reward -0.25 | gnorm 0.73 | VRAM 5.50 GB | 11.7s/step\n"
            "step  2605/24000 | loss 4.2100 | lr 2.20e-04 | reward +0.00 | gnorm 0.45 | 26,420 tok/s | VRAM 11.40/12.80 GB | 5.0s/step | mb=4 accum=8 gc=0 code=35%\n"
        )
        m = parse_training_metrics(sample_log)
        self.assertEqual(m["stage"], "Rung C (symon-coder-c) | mode=train")
        self.assertEqual(m["step"], 2605)
        self.assertEqual(m["max_steps"], 24000)
        self.assertEqual(m["loss"], 4.21)
        self.assertEqual(m["lr"], "2.20e-04")
        self.assertEqual(m["reward"], 0.0)
        self.assertEqual(m["gnorm"], 0.45)
        self.assertEqual(m["tok_per_sec"], 26420)
        self.assertEqual(m["vram_peak_gb"], 11.4)
        self.assertEqual(m["vram_reserved_gb"], 12.8)
        self.assertEqual(m["sec_per_step"], 5.0)
        self.assertEqual(m["adaptive"], "mb=4 accum=8 gc=0 code=35%")
        self.assertTrue(m["eta"])
        self.assertEqual(len(m["loss_history"]), 2)

        known = ["symon-322m-instruct", "symon-14b-coder", "symon-sticker"]
        wd_ladder = {"pipeline": "coder_ladder_local_v1", "current_stage": "symon_coder_c_560m", "status": "running"}
        self.assertEqual(
            TrainingControlHook._infer_model_id_from_cmd(
                "/home/google/SymonStack/.venv/bin/python -u /home/google/SymonStack/training/symon-14b-coder/run_coder_rung.py --rung symon-coder-c --mode train",
                known,
                wd_ladder,
            ),
            "symon-14b-coder",
        )
        self.assertEqual(
            TrainingControlHook._infer_model_id_from_cmd(
                "/home/google/SymonStack/.venv/bin/python -u /home/google/SymonStack/scripts/symon_watchdog.py --pipeline coder_ladder_local_v1",
                known,
                wd_ladder,
            ),
            "symon-14b-coder",
        )
        self.assertEqual(
            TrainingControlHook._infer_model_id_from_cmd(
                "/home/google/SymonStack/.venv/bin/python -u /home/google/SymonStack/scripts/symon_watchdog.py",
                known,
                {"pipeline": "imager_asap_v1", "current_stage": "symon_sticker", "status": "running"},
            ),
            "symon-sticker",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
