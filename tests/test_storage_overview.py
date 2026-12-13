#!/usr/bin/env python3
"""Deterministic unit & route contract tests for authoritative storage overview separation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "engine" / "api") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "engine" / "api"))


class StorageOverviewTests(unittest.TestCase):
    def test_01_storage_overview_distinguishes_all_five_tiers(self) -> None:
        from hooks.backup_hook import SqliteBackupManager
        from hooks.telemetry_hook import storage_overview

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            training = root / "training"
            (training / "symon-27b" / "checkpoints").mkdir(parents=True)
            (training / "symon-27b" / "checkpoints" / "adapter.safetensors").write_bytes(b"1234567890")
            (training / "symon-322m-instruct" / "sft").mkdir(parents=True)
            (training / "symon-322m-instruct" / "sft" / "best.pt").write_bytes(b"abcde")

            stranded = root / "minio-data"
            obj_dir = stranded / "symon-model-training" / "symon-322m-instruct" / "pretrain" / "best.pt"
            obj_dir.mkdir(parents=True)
            (obj_dir / "xl.meta").write_bytes(b"xlmeta-bytes")

            data_dir = root / "api_data"
            data_dir.mkdir()
            (data_dir / "symon_auth.sqlite3").write_bytes(b"")
            import sqlite3
            with sqlite3.connect(str(data_dir / "symon_auth.sqlite3")) as conn:
                conn.execute("CREATE TABLE t (x INTEGER)")
                conn.execute("INSERT INTO t VALUES (1)")
            bm = SqliteBackupManager(data_dir=data_dir, backup_dir=root / "backups")
            bm.run_backup(label="test")

            cat = root / "symoncloud-catalog.json"
            cat.write_text(
                json.dumps({"updated_utc": "2026-12-13T00:00:00Z", "artifacts": [{"name": "a.ipa", "size_bytes": 1024}]}),
                encoding="utf-8",
            )
            bisync_log = root / "bisync.log"
            bisync_log.write_text("2026/12/13 INFO: Synced OK\n", encoding="utf-8")

            signed_dir = root / "signed"
            signed_dir.mkdir()
            (signed_dir / "SyMoNeuRaL.ipa").write_bytes(b"ipa-bytes")

            ov = storage_overview(
                artifacts_result={
                    "ok": True,
                    "bucket": "local/symon-model-training",
                    "items": [{"key": "symon-322m-instruct/sft/best.pt", "size_bytes": 5}],
                },
                backup_manager=bm,
                training_root=training,
                stranded_dir=stranded,
                catalog_path=cat,
                bisync_log_path=bisync_log,
                signed_dir=signed_dir,
            )

            self.assertEqual(ov["minio_bucket"]["object_count"], 1)
            self.assertEqual(ov["minio_bucket"]["stranded_precutover_store"]["xl_meta_objects"], 1)
            self.assertEqual(ov["minio_bucket"]["stranded_precutover_store"]["status"], "awaiting_verified_migration")
            weights = ov["unsynchronized_artifacts"]["training_weights"]
            self.assertEqual(weights["total_count"], 2)
            self.assertEqual(weights["not_in_live_minio_count"], 1)
            self.assertEqual(weights["sample_missing_keys"], ["symon-27b/checkpoints/adapter.safetensors"])
            self.assertEqual(ov["backups"]["snapshot_count"], 1)
            self.assertEqual(ov["symoncloud"]["dev_storage"]["catalog_count"], 1)
            self.assertTrue(ov["symoncloud"]["personal_gdrive_bisync"]["separate_from_minio_and_dev"])
            self.assertEqual(ov["symoncloud"]["personal_gdrive_bisync"]["log_tail"], "2026/12/13 INFO: Synced OK")

    def test_02_admin_endpoints_expose_clean_storage_without_path_leaks(self) -> None:
        import app as api_module
        from hooks.auth_hook import AuthAccessHook

        with tempfile.TemporaryDirectory() as tmp:
            old_auth = api_module.auth_hook
            old_list = api_module.list_artifacts
            old_req = api_module.REQUIRE_AUTH_ENV
            api_module.REQUIRE_AUTH_ENV = True
            api_module.auth_hook = AuthAccessHook(Path(tmp) / "auth.sqlite3")
            api_module.list_artifacts = lambda: {
                "ok": True,
                "bucket": "local/symon-model-training",
                "count": 0,
                "total_gib": 0.0,
                "items": [],
            }
            try:
                api_module.auth_hook.create_user("owner@example.com", role="owner", password="Password123!")
                c = TestClient(api_module.app)
                self.assertEqual(c.post("/api/auth/login", json={"email": "owner@example.com", "password": "Password123!"}).status_code, 200)

                r_minio = c.get("/api/admin/minio/checkpoints")
                self.assertEqual(r_minio.status_code, 200)
                raw = r_minio.text
                for forbidden in ("127.0.0.1", "localhost", ":9000", ":9001", "/home/google", "minio-data", "MINIO_ROOT", "accessKey", "secretKey"):
                    self.assertNotIn(forbidden, raw)
                doc_minio = r_minio.json()
                self.assertIn("storage_summary", doc_minio)
                self.assertIn("stranded_precutover_store", doc_minio["storage_summary"])
                self.assertIn("unsynced_local_weights", doc_minio["storage_summary"])

                r_ops = c.get("/api/admin/ops/overview")
                self.assertEqual(r_ops.status_code, 200)
                doc_ops = r_ops.json()
                self.assertIn("storage", doc_ops)
                self.assertIn("physical_disks", doc_ops["storage"])
                self.assertIn("minio_bucket", doc_ops["storage"])
                self.assertIn("symoncloud", doc_ops["storage"])

                r_eng = c.get("/api/admin/engineering/overview")
                self.assertEqual(r_eng.status_code, 200)
                doc_eng = r_eng.json()
                self.assertIn("storage_overview", doc_eng["storage"])
            finally:
                api_module.auth_hook = old_auth
                api_module.list_artifacts = old_list
                api_module.REQUIRE_AUTH_ENV = old_req


if __name__ == "__main__":
    unittest.main(verbosity=2)
