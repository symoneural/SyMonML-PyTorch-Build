#!/usr/bin/env python3
"""Unit & concurrency tests for online SQLite backups, verification/restore, and GPU queue drain guard."""
from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.backup_hook import SqliteBackupManager  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
from engine.api.hooks.queue_guard import ChatQueueGuard, QueueBusyError  # noqa: E402


class BackupAndResilienceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon-backup-test-")
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir = self.tmp / "backups"

        self.auth = AuthAccessHook(self.data_dir / "symon_auth.sqlite3")
        self.billing = BillingLedgerHook(self.data_dir / "symon_billing.sqlite3")
        self.mgr = SqliteBackupManager(data_dir=self.data_dir, backup_dir=self.backup_dir, keep_last=2)

    def tearDown(self) -> None:
        self.mgr.stop_scheduler()
        self._tmp.cleanup()

    def test_online_wal_backup_verify_prune_corrupt_and_restore(self) -> None:
        _tok, u1 = self.auth.register_customer("b1@example.test", "StrongPass!123")
        self.billing.credit_tokens(user_id=u1["id"], email=u1["email"], tokens=1000, kind="admin_grant")

        # Concurrent writes during online backup must never block or corrupt snapshot
        stop_wr = threading.Event()
        errors: list[Exception] = []

        def _writer() -> None:
            idx = 0
            while not stop_wr.is_set() and idx < 25:
                try:
                    idx += 1
                    self.billing.credit_tokens(user_id=u1["id"], email=u1["email"], tokens=10, kind="admin_grant")
                except Exception as exc:
                    errors.append(exc)
                time.sleep(0.005)

        t = threading.Thread(target=_writer)
        t.start()
        s1 = self.mgr.run_backup(label="hot1")
        time.sleep(0.02)
        s2 = self.mgr.run_backup(label="hot2")
        time.sleep(0.02)
        s3 = self.mgr.run_backup(label="hot3")
        stop_wr.set()
        t.join()

        self.assertEqual(errors, [])
        self.assertTrue(s1["all_ok"])
        self.assertTrue(s3["all_ok"])
        self.assertGreaterEqual(s3["database_count"], 2)

        # keep_last=2 pruned oldest snapshot (hot1)
        listed = self.mgr.list_backups()
        self.assertEqual(listed["snapshot_count"], 2)
        snap_ids = [s["snapshot_id"] for s in listed["snapshots"]]
        self.assertNotIn(s1["snapshot_id"], snap_ids)
        self.assertIn(s2["snapshot_id"], snap_ids)
        self.assertIn(s3["snapshot_id"], snap_ids)

        # Verify integrity + restore cleanly to an alternate directory
        ver = self.mgr.verify_backup(s3["snapshot_id"])
        self.assertTrue(ver["ok"])
        restore_dir = self.tmp / "restored"
        rst = self.mgr.restore_backup(s3["snapshot_id"], target_dir=restore_dir)
        self.assertTrue(rst["ok"])
        self.assertIn("symon_billing.sqlite3", rst["restored_files"])
        restored_bill = BillingLedgerHook(restore_dir / "symon_billing.sqlite3")
        self.assertGreaterEqual(restored_bill.get_balance(u1["id"]), 1000)

        # Corrupting a backed-up file MUST fail verify and abort restore
        target_corrupt = self.backup_dir / s2["snapshot_id"] / "symon_billing.sqlite3"
        target_corrupt.write_bytes(b"corrupted-bytes")
        bad_ver = self.mgr.verify_backup(s2["snapshot_id"])
        self.assertFalse(bad_ver["ok"])
        with self.assertRaises(RuntimeError):
            self.mgr.restore_backup(s2["snapshot_id"], target_dir=self.tmp / "bad_out")

    def test_queue_guard_pause_drain_and_telemetry(self) -> None:
        g = ChatQueueGuard(max_concurrent=1, max_queue_depth=4, burst_window_sec=10.0, burst_max_reqs=3)
        t1 = g.enter("u1")
        self.assertTrue(t1.granted)
        t2 = g.enter("u2")
        self.assertFalse(t2.granted)

        # Pause admissions (like GPU imager swap), finish t1 -> t2 stays queued while paused!
        g.pause_admissions()
        self.assertFalse(g.wait_until_idle(timeout_sec=0.05))
        t1.release()
        self.assertTrue(g.wait_until_idle(timeout_sec=0.5))
        self.assertFalse(t2.granted)
        st_paused = g.status()
        self.assertTrue(st_paused["paused"])
        self.assertEqual(st_paused["active"], 0)
        self.assertEqual(st_paused["queued"], 1)

        # Resuming admissions immediately promotes t2
        g.resume_admissions()
        self.assertTrue(t2.granted)
        t2.release()
        st_done = g.status()
        self.assertFalse(st_done["paused"])
        self.assertEqual(st_done["completed_turns"], 2)
        self.assertGreaterEqual(st_done["peak_active"], 1)

        # Burst cap increments rejected_burst counter
        with self.assertRaises(QueueBusyError):
            for _ in range(5):
                g.enter("bursty")
        self.assertGreaterEqual(g.status()["rejected_burst"], 1)

        # Fair Ultra vs Standard lane scheduling: cap ultra concurrency to 1 while standard skips ahead cleanly
        g_fair = ChatQueueGuard(max_concurrent=2, max_ultra_concurrent=1, max_queue_depth=8)
        u1 = g_fair.enter("u_a", lane="ultra")
        u2 = g_fair.enter("u_b", lane="ultra")
        s1 = g_fair.enter("s_a", lane="standard")
        self.assertTrue(u1.granted)
        self.assertFalse(u2.granted)
        self.assertTrue(s1.granted)
        st_fair = g_fair.status()
        self.assertEqual(st_fair["active_ultra"], 1)
        self.assertEqual(st_fair["queued_ultra"], 1)
        s1.release()
        u1.release()
        self.assertTrue(u2.granted)
        u2.release()

    def test_admin_backup_endpoints_rbac(self) -> None:
        from engine.api import app as api_module  # noqa: E402

        orig_auth, orig_bm = api_module.auth_hook, api_module.backup_manager
        api_module.auth_hook = self.auth
        api_module.backup_manager = self.mgr

        def _restore() -> None:
            api_module.auth_hook = orig_auth
            api_module.backup_manager = orig_bm

        self.addCleanup(_restore)

        cust_tok, _ = self.auth.register_customer("bk-cust@example.test", "StrongPass!123")
        own_tok, _ = self.auth.register_customer("bk-own@example.test", "StrongPass!123")
        with self.auth._connect() as c:
            c.execute("UPDATE users SET role='owner' WHERE email='bk-own@example.test'")

        c_anon = TestClient(api_module.app)
        c_cust = TestClient(api_module.app)
        c_cust.cookies.set("symon_session", cust_tok)
        c_own = TestClient(api_module.app)
        c_own.cookies.set("symon_session", own_tok)
        hdrs = {"Origin": "https://symoneural.com"}

        self.assertEqual(c_anon.get("/api/admin/backups").status_code, 401)
        self.assertEqual(c_cust.get("/api/admin/backups").status_code, 403)
        self.assertEqual(c_cust.post("/api/admin/backups/run", json={}, headers=hdrs).status_code, 403)

        r_run = c_own.post("/api/admin/backups/run", json={"label": "api_test"}, headers=hdrs)
        self.assertEqual(r_run.status_code, 200)
        snap_id = r_run.json()["snapshot_id"]
        r_ver = c_own.post("/api/admin/backups/verify", json={"snapshot_id": snap_id}, headers=hdrs)
        self.assertEqual(r_ver.status_code, 200)
        self.assertTrue(r_ver.json()["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
