#!/usr/bin/env python3
"""Deterministic unit tests for shared.storage.minio_recovery safety & parity logic."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.storage.minio_recovery import (  # noqa: E402
    ArtifactChecksum,
    LocalWeightEntry,
    apply_recovery,
    b64_sha256_to_hex,
    backup_live_bucket_to_symoncloud,
    build_reconciliation_plan,
    discover_local_weights,
    hex_to_b64_sha256,
    inspect_stranded_store_summary,
    load_expected_manifest_items,
    render_recovery_markdown,
    verify_live_against_manifest,
)


class MinioRecoveryTests(unittest.TestCase):
    def test_01_sha256_base64_hex_roundtrip(self) -> None:
        digest_hex = hashlib.sha256(b"symoneural-minio-parity").hexdigest()
        b64 = hex_to_b64_sha256(digest_hex)
        self.assertEqual(b64_sha256_to_hex(b64), digest_hex)
        self.assertEqual(b64_sha256_to_hex("not-valid-base64!!!"), "")

    def test_02_reconciliation_classifies_identical_recoverable_local_and_conflict(self) -> None:
        sha_a = hashlib.sha256(b"weights-a").hexdigest()
        sha_b = hashlib.sha256(b"weights-b").hexdigest()
        sha_c = hashlib.sha256(b"weights-c").hexdigest()
        sha_c_diff = hashlib.sha256(b"weights-c-modified").hexdigest()
        sha_d = hashlib.sha256(b"weights-d").hexdigest()

        stranded = [
            ArtifactChecksum(
                key="track/model_stranded_only.pt",
                bucket="symon-model-training",
                size_bytes=100,
                last_modified="2026-12-10T00:00:00Z",
                etag="etag1",
                metadata_sha256_b64=hex_to_b64_sha256(sha_a),
                metadata_sha256_hex=sha_a,
                stream_sha256_hex=sha_a,
                stream_sha256_b64=hex_to_b64_sha256(sha_a),
                checksum_verified=True,
            ),
            ArtifactChecksum(
                key="track/model_shared_match.pt",
                bucket="symon-model-training",
                size_bytes=200,
                last_modified="2026-12-10T00:00:00Z",
                etag="etag2",
                metadata_sha256_b64=hex_to_b64_sha256(sha_b),
                metadata_sha256_hex=sha_b,
                stream_sha256_hex=sha_b,
                stream_sha256_b64=hex_to_b64_sha256(sha_b),
                checksum_verified=True,
            ),
            ArtifactChecksum(
                key="track/model_conflict.pt",
                bucket="symon-model-training",
                size_bytes=300,
                last_modified="2026-12-10T00:00:00Z",
                etag="etag3",
                metadata_sha256_b64=hex_to_b64_sha256(sha_c),
                metadata_sha256_hex=sha_c,
                stream_sha256_hex=sha_c,
                stream_sha256_b64=hex_to_b64_sha256(sha_c),
                checksum_verified=True,
            ),
        ]
        local_weights = [
            LocalWeightEntry(
                key="track/model_shared_match.pt",
                local_path="/tmp/model_shared_match.pt",
                size_bytes=200,
                sha256_hex=sha_b,
                sha256_b64=hex_to_b64_sha256(sha_b),
            ),
            LocalWeightEntry(
                key="track/model_conflict.pt",
                local_path="/tmp/model_conflict.pt",
                size_bytes=305,
                sha256_hex=sha_c_diff,
                sha256_b64=hex_to_b64_sha256(sha_c_diff),
            ),
            LocalWeightEntry(
                key="track/model_local_only.gguf",
                local_path="/tmp/model_local_only.gguf",
                size_bytes=400,
                sha256_hex=sha_d,
                sha256_b64=hex_to_b64_sha256(sha_d),
            ),
        ]

        plan = build_reconciliation_plan(stranded, [], local_weights)
        s = plan["summary"]
        self.assertEqual(s["recoverable_from_stranded_only"], 1)
        self.assertEqual(s["stranded_and_local_identical"], 1)
        self.assertEqual(s["conflicts_differing_sha256"], 1)
        self.assertEqual(s["local_weights_unsynced"], 1)
        by_key = {row["key"]: row for row in plan["entries"]}
        self.assertEqual(by_key["track/model_stranded_only.pt"]["classification"], "recoverable_from_stranded_only")
        self.assertEqual(by_key["track/model_shared_match.pt"]["classification"], "stranded_and_local_identical")
        self.assertEqual(by_key["track/model_conflict.pt"]["classification"], "conflict_differing_sha256")
        self.assertEqual(by_key["track/model_local_only.gguf"]["classification"], "local_weights_unsynced")

        md = render_recovery_markdown(
            {
                "generated_utc": "2026-12-13T00:00:00Z",
                "bucket": "symon-model-training",
                "stranded": {"source_dir": "/tmp/src", "items": [item.__dict__ for item in stranded]},
                "live": {"alias": "local", "items": []},
                "local_weights": {"root": "/tmp/training", "items": [w.__dict__ for w in local_weights]},
                "reconciliation": plan,
            }
        )
        self.assertIn("`3/3` streamed", md)
        self.assertIn("conflict_differing_sha256", md)

    def test_03_discover_local_weights_and_stranded_dir_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            weight_dir = root / "training/symon-test/checkpoints"
            weight_dir.mkdir(parents=True)
            (weight_dir / "step_10.pt").write_bytes(b"pt-bytes")
            (weight_dir / "notes.txt").write_text("ignore", encoding="utf-8")

            weights = discover_local_weights(root / "training")
            self.assertEqual(len(weights), 1)
            self.assertEqual(weights[0].key, "symon-test/checkpoints/step_10.pt")
            self.assertEqual(weights[0].sha256_hex, hashlib.sha256(b"pt-bytes").hexdigest())

            stranded_bucket = root / "minio-data/symon-model-training/foo/bar.pt"
            stranded_bucket.mkdir(parents=True)
            (stranded_bucket / "xl.meta").write_bytes(b"meta")
            summary = inspect_stranded_store_summary(root / "minio-data")
            self.assertTrue(summary["exists"])
            self.assertEqual(summary["xl_meta_objects"], 1)
            self.assertEqual(summary["status"], "awaiting_verified_migration")

    def test_04_apply_refuses_without_confirm_flag(self) -> None:
        with self.assertRaises(PermissionError):
            apply_recovery(confirm_live_recovery=False)
        proc = subprocess.run(
            [sys.executable, "-m", "shared.storage.minio_recovery", "--apply"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("confirm-live-recovery", proc.stderr + proc.stdout)

    def test_05_manifest_live_and_symoncloud_verification_receipts(self) -> None:
        sha_a = hashlib.sha256(b"payload-a").hexdigest()
        sha_b = hashlib.sha256(b"payload-b").hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            manifest_path = td / "manifest.json"
            receipt_path = td / "receipt.md"
            manifest_path.write_text(
                json.dumps(
                    {
                        "bucket": "symon-model-training",
                        "stranded": {
                            "items": [
                                {
                                    "key": "track/a.pt",
                                    "size_bytes": 9,
                                    "stream_sha256_hex": sha_a,
                                    "metadata_sha256_hex": sha_a,
                                }
                            ]
                        },
                        "local_weights": {
                            "items": [
                                {
                                    "key": "track/b.safetensors",
                                    "size_bytes": 9,
                                    "sha256_hex": sha_b,
                                }
                            ]
                        },
                    }
                ),
                encoding="utf-8",
            )
            expected = load_expected_manifest_items(manifest_path)
            self.assertEqual([e["key"] for e in expected], ["track/a.pt", "track/b.safetensors"])

            fake_live = [
                ArtifactChecksum("track/a.pt", "symon-model-training", 9, "", "e1", "", sha_a, sha_a, "", True),
                ArtifactChecksum("track/b.safetensors", "symon-model-training", 9, "", "e2", "", sha_b, sha_b, "", True),
            ]
            with mock.patch("shared.storage.minio_recovery.find_mc", return_value="/usr/local/bin/mc"), mock.patch(
                "shared.storage.minio_recovery.collect_bucket_inventory", return_value=fake_live
            ):
                live_res = verify_live_against_manifest(manifest_path=manifest_path, receipt_out=receipt_path)
            self.assertTrue(live_res["ok"])
            self.assertEqual(live_res["verified_count"], 2)

            fake_cloud_json = json.dumps(
                [
                    {"Path": "track/a.pt", "Size": 9, "IsDir": False, "Hashes": {"sha256": sha_a}},
                    {"Path": "track/b.safetensors", "Size": 9, "IsDir": False, "Hashes": {"sha256": sha_b}},
                ]
            )
            fake_proc = subprocess.CompletedProcess(["rclone"], 0, stdout=fake_cloud_json, stderr="")
            with mock.patch("shared.storage.minio_recovery.shutil.which", return_value="/usr/bin/rclone"), mock.patch(
                "shared.storage.minio_recovery.subprocess.run", return_value=fake_proc
            ):
                cloud_res = backup_live_bucket_to_symoncloud(
                    manifest_path=manifest_path,
                    verify_only=True,
                    live_result=live_res,
                    receipt_out=receipt_path,
                )
            self.assertTrue(cloud_res["ok"])
            self.assertEqual(cloud_res["verified_count"], 2)
            receipt_txt = receipt_path.read_text(encoding="utf-8")
            self.assertIn("`2`", receipt_txt)
            self.assertIn("`PASS`", receipt_txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
