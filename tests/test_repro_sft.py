#!/usr/bin/env python3
"""CPU-only unit tests for reproducible 36k -> Chat SFT baseline runner (repro_sft.py).

Verifies:
  1. Offline local Parquet shard freezing via --shards-manifest (fixed order, SHA-256 verified)
  2. Refusal on tampered local Parquet shard (hash/size mismatch)
  3. Refusal on wrong revision/provenance in shards_manifest.json
  4. Refusal on bad frozen dataset digest (verify + run)
  5. Refusal on bad checkpoint digest (run)
  6. Refusal on train/validation prompt-group overlap (verify + run)
  7. Refusal to write frozen dataset or run outputs inside the repo checkout
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parent.parent
SFT_DIR = REPO_ROOT / "SymonTraining" / "learn_by_interaction" / "sft_chat_322m"
RUNNER = SFT_DIR / "repro_sft.py"

if str(SFT_DIR) not in sys.path:
    sys.path.insert(0, str(SFT_DIR))

import repro_sft  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_parquet_shard(path: Path, dialogues: list[list[dict[str, str]]]) -> dict:
    table = pa.table({"messages": dialogues})
    pq.write_table(table, path)
    return {
        "filename": path.name,
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "sha256": _sha256(path),
    }


def _make_manifest(path: Path, shards: list[dict], *, full_revision: str = repro_sft.FULL_REVISION) -> Path:
    doc = {
        "schema": 1,
        "dataset": repro_sft.DATASET,
        "split": "train_sft",
        "revision": repro_sft.REVISION,
        "full_revision": full_revision,
        "shards": shards,
    }
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


class ReproSftOfflineFixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="symon_repro_sft_test_")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _build_two_shard_fixture(self, n_per_shard: int = 25) -> tuple[Path, list[Path]]:
        # Construct 50 distinct dialogues spanning 2 shards so both train and val are populated
        shard_paths: list[Path] = []
        entries: list[dict] = []
        for s_idx in range(2):
            dialogues = []
            for i in range(n_per_shard):
                gid = s_idx * n_per_shard + i
                dialogues.append([
                    {"role": "user", "content": f"Question topic number {gid}: explain concept {gid} concisely."},
                    {"role": "assistant", "content": f"Answer for topic {gid}: here is a clear explanation of concept {gid}."},
                ])
            p = self.tmp / f"train_sft-0000{s_idx}-of-00002.parquet"
            entries.append(_write_parquet_shard(p, dialogues))
            shard_paths.append(p)
        manifest = _make_manifest(self.tmp / "shards_manifest.json", entries)
        return manifest, shard_paths

    def test_1_offline_local_shard_freeze_fixed_order_and_disjoint_split(self) -> None:
        manifest, _ = self._build_two_shard_fixture(n_per_shard=25)
        out_a = self.tmp / "frozen_a.json"
        out_b = self.tmp / "frozen_b.json"

        old_hub = os.environ.get("HF_HUB_OFFLINE")
        old_ds = os.environ.get("HF_DATASETS_OFFLINE")
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_DATASETS_OFFLINE"] = "1"
        try:
            repro_sft.freeze(out_a, shards_manifest=manifest, count=40)
            repro_sft.freeze(out_b, shards_manifest=manifest, count=40)
        finally:
            if old_hub is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = old_hub
            if old_ds is None:
                os.environ.pop("HF_DATASETS_OFFLINE", None)
            else:
                os.environ["HF_DATASETS_OFFLINE"] = old_ds

        # Exact byte-for-byte determinism across repeated offline freezes
        self.assertEqual(out_a.read_bytes(), out_b.read_bytes())
        data = json.loads(out_a.read_text(encoding="utf-8"))
        self.assertEqual(data["full_revision"], repro_sft.FULL_REVISION)
        self.assertEqual(data["shards_manifest_sha256"], _sha256(manifest))
        train, val = repro_sft.verify(data, expected_n=40)
        self.assertEqual(len(train) + len(val), 40)
        self.assertGreater(len(train), 0)
        self.assertGreater(len(val), 0)

    def test_2_refuses_tampered_local_shard_hash_or_size(self) -> None:
        manifest, shard_paths = self._build_two_shard_fixture(n_per_shard=25)
        # Tamper 1 byte in shard 1 (same size) -> hash mismatch
        raw = bytearray(shard_paths[1].read_bytes())
        raw[-1] ^= 0x01
        shard_paths[1].write_bytes(bytes(raw))

        with self.assertRaisesRegex(ValueError, "Shard hash mismatch"):
            repro_sft.freeze(self.tmp / "should_fail_hash.json", shards_manifest=manifest, count=40)
        self.assertFalse((self.tmp / "should_fail_hash.json").exists())

        # Truncate shard 0 -> size mismatch
        shard_paths[0].write_bytes(shard_paths[0].read_bytes()[:-4])
        with self.assertRaisesRegex(ValueError, "Shard size mismatch"):
            repro_sft.freeze(self.tmp / "should_fail_size.json", shards_manifest=manifest, count=40)
        self.assertFalse((self.tmp / "should_fail_size.json").exists())

    def test_3_refuses_wrong_manifest_revision(self) -> None:
        _, shard_paths = self._build_two_shard_fixture(n_per_shard=10)
        bad_manifest = _make_manifest(
            self.tmp / "bad_rev_manifest.json",
            [{"filename": p.name, "path": str(p), "size_bytes": p.stat().st_size, "sha256": _sha256(p)} for p in shard_paths],
            full_revision="0" * 40,
        )
        with self.assertRaisesRegex(ValueError, "Unexpected local shard manifest provenance or revision"):
            repro_sft.freeze(self.tmp / "should_fail_rev.json", shards_manifest=bad_manifest, count=10)

    def test_4_refuses_bad_data_hash_bad_ckpt_hash_and_overlap(self) -> None:
        # Build synthetic 40-row dataset and verify overlap rejection + digest refusal
        train = [[[100 + i, 50, 200, 201], [-100, -100, 200, 201]] for i in range(35)]
        val = [[[200 + j, 50, 202, 203], [-100, -100, 202, 203]] for j in range(5)]
        doc = {
            "schema": 1,
            "dataset": repro_sft.DATASET,
            "revision": repro_sft.REVISION,
            "context": repro_sft.CONTEXT,
            "train": train,
            "val": val,
        }
        repro_sft.verify(doc, expected_n=40)

        # Introduce exact prompt-prefix overlap between train[0] and val[0]
        bad_doc = json.loads(json.dumps(doc))
        bad_doc["val"][0][0][:2] = bad_doc["train"][0][0][:2]
        with self.assertRaisesRegex(ValueError, "Prompt group overlaps across train and validation"):
            repro_sft.verify(bad_doc, expected_n=40)

        # CLI verify rejects bad data hash; CLI run rejects bad checkpoint hash
        frozen = self.tmp / "small.json"
        frozen.write_bytes(repro_sft.encoded(doc))
        bad_ckpt = self.tmp / "bad.pt"
        bad_ckpt.write_bytes(b"wrong-checkpoint")

        sub_env = {**os.environ, "HOME": str(self.tmp)}
        r_bad_data = subprocess.run(
            [sys.executable, str(RUNNER), "verify", str(frozen), "0" * 64],
            cwd=str(REPO_ROOT),
            env=sub_env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(r_bad_data.returncode, 0)
        self.assertIn("Frozen data digest mismatch", r_bad_data.stderr)

        r_bad_ckpt = subprocess.run(
            [sys.executable, str(RUNNER), "run", str(frozen), _sha256(frozen), str(bad_ckpt), str(self.tmp / "out")],
            cwd=str(REPO_ROOT),
            env=sub_env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(r_bad_ckpt.returncode, 0)
        self.assertIn("Frozen data or 36k checkpoint digest mismatch", r_bad_ckpt.stderr)
        self.assertFalse((self.tmp / "out").exists())

    def test_5_repo_path_guard_refuses_tracked_allows_gitignored_project_dirs(self) -> None:
        manifest, _ = self._build_two_shard_fixture(n_per_shard=20)
        # Non-gitignored in-repo path MUST be refused for both freeze and run
        tracked_out = SFT_DIR / "should_never_write_tracked.json"
        with self.assertRaisesRegex(ValueError, "outside tracked checkout paths"):
            repro_sft.freeze(tracked_out, shards_manifest=manifest, count=30)
        self.assertFalse(tracked_out.exists())
        self.assertFalse(repro_sft._is_gitignored_in_repo(SFT_DIR / "bad_run_dir", repro_sft.ALLOWED_IN_REPO_RUNS_DIR))

        # Documented gitignored project-local directories MUST be accepted by the path guard
        gitignored_run = SFT_DIR / "runs" / "repro-36k" / "cpu-test-candidate"
        gitignored_data = SFT_DIR / "data" / "repro-36k" / "cpu-test-freeze.json"
        self.assertTrue(repro_sft._is_gitignored_in_repo(gitignored_run, repro_sft.ALLOWED_IN_REPO_RUNS_DIR))
        self.assertTrue(repro_sft._is_gitignored_in_repo(gitignored_data, repro_sft.ALLOWED_IN_REPO_DATA_DIR))
        # Cross-directory (data/ path passed to runs/ guard) must still be refused
        self.assertFalse(repro_sft._is_gitignored_in_repo(gitignored_data, repro_sft.ALLOWED_IN_REPO_RUNS_DIR))


if __name__ == "__main__":
    unittest.main(verbosity=2)
