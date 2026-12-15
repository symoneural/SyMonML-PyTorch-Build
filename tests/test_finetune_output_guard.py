#!/usr/bin/env python3
"""Disposable-file tests for fail-closed output-path isolation in finetune_symon27b.py.

NEVER executes training, LoRA, merge, quantization, or touches production models.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.storage.artifact_guard import (  # noqa: E402
    ArtifactOutputGuardError,
    safe_publish_isolated_artifact,
    validate_isolated_model_output,
)


def _load_finetune_module():
    mod_path = REPO_ROOT / "training" / "symon-27b" / "finetune_symon27b.py"
    spec = importlib.util.spec_from_file_location("finetune_symon27b_isolated_test", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FinetuneOutputGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="symon-ft-guard-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.fake_prod_root = self.tmp / "fake_prod_cache"
        self.fake_prod_root.mkdir(parents=True, exist_ok=True)
        self.fake_prod_gguf = self.fake_prod_root / "Symon-27B-IQ4_XS.gguf"
        self.fake_prod_gguf.write_bytes(b"LIVE-PRODUCTION-MODEL-BYTES")
        self.isolated_dir = self.tmp / "isolated_out"
        self.isolated_dir.mkdir(parents=True, exist_ok=True)

    def test_01_finetune_module_refuses_missing_output_and_real_production_paths(self) -> None:
        ft = _load_finetune_module()
        # Missing --output-dir / --output-gguf fails closed
        with self.assertRaises(ArtifactOutputGuardError):
            ft.resolve_isolated_target_gguf(None, output_dir=None)

        # Direct real production serving GGUF fails closed
        with self.assertRaises(ArtifactOutputGuardError):
            ft.resolve_isolated_target_gguf(ft.PRODUCTION_SERVING_GGUF_FORBIDDEN)

        # Any path inside /home/google/.cache/symon-preview-models or /MinIO fails closed
        with self.assertRaises(ArtifactOutputGuardError):
            ft.resolve_isolated_target_gguf("/home/google/.cache/symon-preview-models/any-candidate.gguf")
        with self.assertRaises(ArtifactOutputGuardError):
            ft.resolve_isolated_target_gguf("/MinIO/models/candidate.gguf")

        # Symlink in isolated dir pointing to production cache directory fails closed
        sym_dir = self.tmp / "sneaky_link_dir"
        sym_dir.symlink_to("/home/google/.cache/symon-preview-models")
        with self.assertRaises(ArtifactOutputGuardError):
            ft.resolve_isolated_target_gguf(sym_dir / "Symon-27B-IQ4_XS.gguf")

        # Symlink file pointing to production serving alias fails closed
        sym_file = self.isolated_dir / "alias.gguf"
        sym_file.symlink_to(ft.PRODUCTION_SERVING_GGUF_FORBIDDEN)
        with self.assertRaises(ArtifactOutputGuardError):
            ft.resolve_isolated_target_gguf(sym_file)

        # Clean isolated path succeeds
        ok_path = ft.resolve_isolated_target_gguf(None, output_dir=self.isolated_dir)
        self.assertEqual(ok_path, (self.isolated_dir / "Symon-27B-IQ4_XS.candidate.gguf").resolve())

    def test_02_cli_preflight_refuses_production_target_without_loading_torch(self) -> None:
        script = REPO_ROOT / "training" / "symon-27b" / "finetune_symon27b.py"
        # --skip-train with no --output-dir must fail closed immediately
        r1 = subprocess.run(
            [sys.executable, str(script), "--skip-train"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(r1.returncode, 0)
        self.assertIn("ArtifactOutputGuardError", r1.stderr)

        # --skip-train targeting live serving GGUF must fail closed immediately
        r2 = subprocess.run(
            [
                sys.executable,
                str(script),
                "--skip-train",
                "--output-gguf",
                "/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("protected production path", r2.stderr)

    def test_03_disposable_alias_existing_overwrite_and_safe_isolated_publish(self) -> None:
        # 1. Symlink parent to disposable protected root refused
        link_parent = self.tmp / "link_to_prod"
        link_parent.symlink_to(self.fake_prod_root)
        with self.assertRaises(ArtifactOutputGuardError):
            validate_isolated_model_output(
                link_parent / "new.gguf",
                protected_roots=(self.fake_prod_root,),
            )

        # 2. SYMON_GGUF_MODEL active env alias refused even outside protected_roots
        env_target = self.isolated_dir / "env_serving.gguf"
        old = os.environ.get("SYMON_GGUF_MODEL")
        os.environ["SYMON_GGUF_MODEL"] = str(env_target)
        try:
            with self.assertRaises(ArtifactOutputGuardError):
                validate_isolated_model_output(env_target, protected_roots=(self.fake_prod_root,))
        finally:
            if old is None:
                os.environ.pop("SYMON_GGUF_MODEL", None)
            else:
                os.environ["SYMON_GGUF_MODEL"] = old

        # 3. Existing isolated file protected from accidental overwrite by default
        existing = self.isolated_dir / "existing.gguf"
        existing.write_bytes(b"KEEP-ME")
        tmp_src = self.isolated_dir / "candidate.gguf.tmp"
        tmp_src.write_bytes(b"NEW-CANDIDATE")
        with self.assertRaises(ArtifactOutputGuardError):
            safe_publish_isolated_artifact(tmp_src, existing, protected_roots=(self.fake_prod_root,))
        self.assertEqual(existing.read_bytes(), b"KEEP-ME")
        self.assertTrue(tmp_src.is_file())

        # 4. Safe publish to fresh isolated path succeeds and never touches fake production file
        fresh = self.isolated_dir / "fresh_candidate.gguf"
        published = safe_publish_isolated_artifact(tmp_src, fresh, protected_roots=(self.fake_prod_root,))
        self.assertEqual(published, fresh.resolve())
        self.assertEqual(fresh.read_bytes(), b"NEW-CANDIDATE")
        self.assertFalse(tmp_src.exists())
        self.assertEqual(self.fake_prod_gguf.read_bytes(), b"LIVE-PRODUCTION-MODEL-BYTES")


if __name__ == "__main__":
    unittest.main(verbosity=2)
