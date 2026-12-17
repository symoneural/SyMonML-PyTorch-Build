#!/usr/bin/env python3
"""Deterministic unit & CLI tests for MinIO -> Local NVMe Weight Checkout/Check-In Audit Control Plane."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.storage.minio_cli import validate_bucket_name, validate_object_key  # noqa: E402
from shared.storage.weight_checkout import (  # noqa: E402
    WeightCheckoutManager,
    compute_file_sha256,
)


class _InMemoryMinioTransport:
    """Deterministic fake MinIO backend for isolated unit testing."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def put(self, bucket: str, key: str, data: bytes) -> str:
        self.objects[(bucket, key)] = data
        return hashlib.sha256(data).hexdigest()

    def stat(self, object_key: str, bucket: str) -> dict[str, Any]:
        blob = self.objects.get((bucket, object_key))
        if blob is None:
            return {"ok": False, "error": "Object not found"}
        return {
            "ok": True,
            "key": object_key,
            "size_bytes": len(blob),
            "etag": hashlib.md5(blob).hexdigest(),
        }

    def download(self, object_key: str, dest_path: Path, bucket: str) -> dict[str, Any]:
        blob = self.objects.get((bucket, object_key))
        if blob is None:
            return {"ok": False, "error": "Object not found"}
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(blob)
        return {"ok": True, "local_path": str(dest_path), "size_bytes": len(blob)}

    def upload(self, src_path: Path, object_key: str, bucket: str) -> dict[str, Any]:
        data = src_path.read_bytes()
        self.objects[(bucket, object_key)] = data
        return {"ok": True, "size_bytes": len(data)}


class WeightCheckoutTests(unittest.TestCase):
    def test_01_key_and_bucket_validation_blocks_traversal(self) -> None:
        self.assertEqual(
            validate_object_key("models/symon-27b/layer0.sm8m"),
            "models/symon-27b/layer0.sm8m",
        )
        self.assertEqual(validate_bucket_name("symon-model-training"), "symon-model-training")
        for bad_key in ("../secret", "/etc/passwd", "a/../b", "foo\x00bar", "a\\b", ""):
            with self.assertRaises(ValueError, msg=f"Expected rejection for {bad_key!r}"):
                validate_object_key(bad_key)
        for bad_bucket in ("../bad", "UPPER", "", "-dash"):
            with self.assertRaises(ValueError):
                validate_bucket_name(bad_bucket)

    def test_02_checkout_readonly_shared_locks_and_release(self) -> None:
        with tempfile.TemporaryDirectory(prefix="symon_weight_co_") as td:
            root = Path(td)
            transport = _InMemoryMinioTransport()
            payload = b"SM8M" + os.urandom(4096)
            expected_sha = transport.put("symon-weights", "mxfp8/layer0.sm8m", payload)

            mgr = WeightCheckoutManager(
                staging_dir=root / "staging",
                ledger_path=root / "ledger.sqlite",
                default_bucket="symon-weights",
                transport=transport,
            )

            # Ledger must be 0600
            self.assertEqual(stat.S_IMODE(mgr.ledger_path.stat().st_mode), 0o600)

            # Shared RO checkout succeeds and hands strictly a local 0400 file path
            l1 = mgr.checkout(
                "mxfp8/layer0.sm8m",
                actor="symon-cuda",
                purpose="inference",
                mode="ro",
                expected_sha256=expected_sha,
            )
            self.assertTrue(l1.local_path.is_file())
            self.assertEqual(l1.checkout_sha256, expected_sha)
            self.assertEqual(stat.S_IMODE(l1.local_path.stat().st_mode), 0o400)

            # Second concurrent RO reader is allowed
            l2 = mgr.checkout("mxfp8/layer0.sm8m", actor="symon-bench", mode="ro")
            self.assertEqual(len(mgr.list_leases(active_only=True)), 2)

            # Concurrent RW checkout MUST be rejected and recorded in audit trail
            with self.assertRaises(RuntimeError):
                mgr.checkout("mxfp8/layer0.sm8m", actor="quantizer", mode="rw")

            # Check in / release both RO leases with local reclaim
            r1 = mgr.checkin(l1.lease_id, reclaim_local=True, note="inference complete")
            r2 = mgr.checkin(l2.lease_id, reclaim_local=True, note="bench complete")
            self.assertEqual(r1["status"], "released")
            self.assertTrue(r1["local_reclaimed"])
            self.assertFalse(l1.local_path.exists())
            self.assertEqual(r2["status"], "released")
            self.assertEqual(len(mgr.list_leases(active_only=True)), 0)

            # Audit chain must be 100% valid (checkout x2 + checkout_rejected + release x2 = 5)
            chain = mgr.verify_audit_chain()
            self.assertTrue(chain["ok"])
            self.assertEqual(chain["entries_verified"], 5)

    def test_03_rw_exclusive_modify_zero_data_loss_and_verified_checkin(self) -> None:
        with tempfile.TemporaryDirectory(prefix="symon_weight_rw_") as td:
            root = Path(td)
            transport = _InMemoryMinioTransport()
            orig = b"ORIGINAL_FP32_WEIGHTS_V1"
            transport.put("symon-weights", "models/base.bin", orig)

            mgr = WeightCheckoutManager(
                staging_dir=root / "staging",
                ledger_path=root / "ledger.sqlite",
                default_bucket="symon-weights",
                transport=transport,
            )

            # Exclusive RW checkout blocks even RO readers
            rw = mgr.checkout("models/base.bin", actor="mxfp8-encoder", mode="rw")
            with self.assertRaises(RuntimeError):
                mgr.checkout("models/base.bin", actor="symon-cuda", mode="ro")

            # Simulate native C++/CUDA encoder mutating/writing quantized output locally
            quantized = b"SM8M_ENCODED_QUANTIZED_V2_PAYLOAD"
            rw.local_path.write_bytes(quantized)
            q_sha, q_size = compute_file_sha256(rw.local_path)

            # Zero-data-loss guard: reclaiming modified file WITHOUT upload MUST be blocked
            with self.assertRaises(ValueError):
                mgr.checkin(rw.lease_id, upload=False, reclaim_local=True)
            self.assertTrue(rw.local_path.is_file())

            # Check in WITH verified upload to a new MinIO versioned key + reclaim local
            ci = mgr.checkin(
                rw.lease_id,
                upload=True,
                dest_object_key="models/base_mxfp8_v2.sm8m",
                reclaim_local=True,
                note="quantized on RTX 5070 Ti",
            )
            self.assertEqual(ci["status"], "checked_in")
            self.assertTrue(ci["modified"])
            self.assertTrue(ci["uploaded"])
            self.assertTrue(ci["remote_verified"])
            self.assertTrue(ci["local_reclaimed"])
            self.assertEqual(ci["sha256"], q_sha)
            self.assertEqual(ci["size_bytes"], q_size)
            self.assertEqual(
                transport.objects[("symon-weights", "models/base_mxfp8_v2.sm8m")],
                quantized,
            )
            self.assertFalse(rw.local_path.exists())

            chain = mgr.verify_audit_chain()
            self.assertTrue(chain["ok"])
            self.assertEqual(chain["entries_verified"], 4)

    def test_04_sha256_mismatch_and_audit_chain_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="symon_weight_tamper_") as td:
            root = Path(td)
            transport = _InMemoryMinioTransport()
            transport.put("symon-weights", "models/w.sm8m", b"GOOD_WEIGHTS")

            mgr = WeightCheckoutManager(
                staging_dir=root / "staging",
                ledger_path=root / "ledger.sqlite",
                default_bucket="symon-weights",
                transport=transport,
            )

            # Wrong expected_sha256 must fail checkout, leave zero staged file, and log audit rejection
            with self.assertRaises(ValueError):
                mgr.checkout("models/w.sm8m", expected_sha256="f" * 64)
            self.assertEqual(len(mgr.list_leases(active_only=True)), 0)

            # Context manager lease auto-releases cleanly
            with mgr.lease("models/w.sm8m", actor="symon-cuda") as wlease:
                self.assertTrue(wlease.local_path.is_file())
                local_copy = wlease.local_path
            self.assertFalse(local_copy.exists())
            self.assertTrue(mgr.verify_audit_chain()["ok"])

            # Directly tamper with an audit row in SQLite and verify verify_audit_chain() catches it!
            conn = sqlite3.connect(str(mgr.ledger_path))
            conn.execute("UPDATE weight_audit_log SET actor = 'forged-actor' WHERE seq = 2")
            conn.commit()
            conn.close()

            broken = mgr.verify_audit_chain()
            self.assertFalse(broken["ok"])
            self.assertEqual(broken["broken_seq"], 2)
            self.assertEqual(broken["reason"], "entry_hash_mismatch")

    def test_05_cli_status_audit_and_verify_chain(self) -> None:
        with tempfile.TemporaryDirectory(prefix="symon_weight_cli_") as td:
            root = Path(td)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "scripts" / "weight_checkout.py"),
                    "--staging-dir",
                    str(root / "staging"),
                    "--ledger-db",
                    str(root / "ledger.sqlite"),
                    "verify-chain",
                ],
                text=True,
                capture_output=True,
                check=True,
                timeout=10,
            )
            data = json.loads(proc.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["entries_verified"], 0)


if __name__ == "__main__":
    unittest.main()
