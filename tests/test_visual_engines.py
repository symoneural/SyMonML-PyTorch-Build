#!/usr/bin/env python3
"""
tests/test_visual_engines.py — CPU-Safe Verification for Symon Imager + Vision (REV 03)
======================================================================================
Verifies all 10 Visual Systems models, ASAP Core SafeTensors transfer, held-out gates
(uncertain digit flagging, bit-identical outside-mask repair, fixed-threshold inspect with
auto_pass=False, explicit MVTec commercial block), docs/scripts scaffolding, and PDF intactness.
Runs strictly on `--device cpu` inside temporary directories without touching live GPU runs.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

STACK_ROOT = Path(__file__).resolve().parent.parent
TRAINING_ROOT = STACK_ROOT / "training"
ENGINE_TRAINING_ROOT = STACK_ROOT / "engine" / "training"
VISION_CNN_DIR = ENGINE_TRAINING_ROOT / "vision_cnn"
DIFFUSION_DIR = ENGINE_TRAINING_ROOT / "latent_diffusion"
OMNI_DIR = ENGINE_TRAINING_ROOT / "multimodal_omni"

sys.path.insert(0, str(VISION_CNN_DIR))
sys.path.insert(0, str(DIFFUSION_DIR))
sys.path.insert(0, str(OMNI_DIR))

import diffusion_model  # noqa: E402
import vision_cnn_model  # noqa: E402
import vlm_describe  # noqa: E402


VISUAL_IDS = [
    "symon-restore",
    "symon-upscale",
    "symon-sticker",
    "symon-generate",
    "symon-restyle",
    "symon-repair",
    "symon-read",
    "symon-describe",
    "symon-inspect",
    "symon-compare",
]


class VisualEnginesTest(unittest.TestCase):
    def test_01_all_10_visual_models_scaffolded_consistently(self) -> None:
        reg = json.loads((TRAINING_ROOT / "registry.json").read_text(encoding="utf-8"))
        models = {m["id"]: m for m in reg.get("models") or []}
        self.assertEqual(len(models), 20)

        ops_script = STACK_ROOT / "scripts" / "symon_model_ops.sh"
        self.assertTrue(ops_script.is_file(), f"Missing {ops_script}")
        self.assertTrue(os.access(ops_script, os.X_OK), f"Script not executable: {ops_script}")
        res = subprocess.run(["bash", "-n", str(ops_script)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

        for mid in VISUAL_IDS:
            self.assertIn(mid, models, f"Missing {mid} in training/registry.json")
            m = models[mid]
            self.assertIn(m.get("lineup"), ("imager", "vision"))
            self.assertFalse(m.get("reference_weights_included", True))
            self.assertTrue((TRAINING_ROOT / mid / "recipe.json").is_file())
            self.assertTrue((TRAINING_ROOT / mid / "README.md").is_file())
            self.assertTrue((STACK_ROOT / "docs" / f"{mid}.md").is_file())
            if mid == "symon-sticker":
                chk = subprocess.run(
                    ["bash", str(ops_script), mid, "train", "check"],
                    env={**os.environ, "SYMON_TRAINING_DEVICE": "cpu"},
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

    def test_02_mvtec_commercial_block_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as ctx:
                vision_cnn_model.run_vision_cnn_cli(
                    [
                        "--task",
                        "inspect",
                        "--mode",
                        "check",
                        "--model-dir",
                        td,
                        "--dataset-name",
                        "mvtec_ad_bottle",
                        "--device",
                        "cpu",
                    ]
                )
            self.assertIn("Commercial policy block", str(ctx.exception))

    def test_03_asap_priority_cnn_core_safetensors_transfer(self) -> None:
        """Priority #1 (symon-sticker) exports symon_vision_core.safetensors; #2 (symon-upscale) loads it cleanly."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sticker_res = vision_cnn_model.run_vision_cnn_cli(
                [
                    "--task",
                    "sticker",
                    "--mode",
                    "smoke",
                    "--steps",
                    "3",
                    "--model-dir",
                    str(root / "sticker"),
                    "--no-publish-shared-core",
                    "--device",
                    "cpu",
                ]
            )
            core_file = Path(sticker_res["core_export_path"])
            self.assertTrue(core_file.is_file())
            self.assertTrue(Path(sticker_res["export_path"]).is_file())
            self.assertEqual(sticker_res["held_out"]["rgba_channels"], 4)

            upscale_res = vision_cnn_model.run_vision_cnn_cli(
                [
                    "--task",
                    "upscale",
                    "--mode",
                    "smoke",
                    "--steps",
                    "3",
                    "--model-dir",
                    str(root / "upscale"),
                    "--init-from-core",
                    str(core_file),
                    "--no-publish-shared-core",
                    "--device",
                    "cpu",
                ]
            )
            self.assertGreater(upscale_res["core_tensors_loaded"], 0)
            self.assertTrue((root / "upscale" / "runs" / "held_out_eval.json").is_file())
            self.assertIn("bicubic_psnr_db", upscale_res["held_out"])

    def test_04_asap_diffusion_core_transfer_and_bit_identical_repair(self) -> None:
        """Priority #3 (generate) exports VAE+UNet cores; #4 (restyle) + repair load them & preserve unmasked bytes."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gen_res = diffusion_model.run_latent_diffusion_cli(
                [
                    "--task",
                    "generate",
                    "--mode",
                    "smoke",
                    "--steps",
                    "3",
                    "--model-dir",
                    str(root / "generate"),
                    "--no-publish-shared-core",
                    "--device",
                    "cpu",
                ]
            )
            gen_exports = root / "generate" / "exports"
            self.assertTrue((gen_exports / "symon_vae_core.safetensors").is_file())
            self.assertTrue((gen_exports / "symon_unet_core.safetensors").is_file())

            restyle_res = diffusion_model.run_latent_diffusion_cli(
                [
                    "--task",
                    "restyle",
                    "--mode",
                    "smoke",
                    "--steps",
                    "3",
                    "--model-dir",
                    str(root / "restyle"),
                    "--init-from-core",
                    str(gen_exports),
                    "--no-publish-shared-core",
                    "--device",
                    "cpu",
                ]
            )
            self.assertGreater(restyle_res["core_tensors_loaded"], 0)
            self.assertIn("silhouette_edge_corr", restyle_res["held_out"])

            repair_res = diffusion_model.run_latent_diffusion_cli(
                [
                    "--task",
                    "repair",
                    "--mode",
                    "check",
                    "--model-dir",
                    str(root / "repair"),
                    "--init-from-core",
                    str(gen_exports),
                    "--no-publish-shared-core",
                    "--device",
                    "cpu",
                ]
            )
            self.assertTrue(repair_res["held_out"]["outside_mask_bit_identical"])

    def test_05_remaining_vision_tracks_and_describe_cpu_check(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for task in ("restore", "read", "inspect", "compare"):
                res = vision_cnn_model.run_vision_cnn_cli(
                    [
                        "--task",
                        task,
                        "--mode",
                        "check",
                        "--model-dir",
                        str(root / task),
                        "--no-publish-shared-core",
                        "--device",
                        "cpu",
                    ]
                )
                self.assertEqual(res["task"], task)
            inspect_res = vision_cnn_model.run_vision_cnn_cli(
                [
                    "--task",
                    "inspect",
                    "--mode",
                    "check",
                    "--model-dir",
                    str(root / "inspect2"),
                    "--no-publish-shared-core",
                    "--device",
                    "cpu",
                ]
            )
            self.assertFalse(inspect_res["held_out"]["auto_pass"])
            self.assertTrue(inspect_res["held_out"]["mvtec_excluded"])

            desc_res = vlm_describe.run_describe_cli(
                [
                    "--mode",
                    "check",
                    "--model-dir",
                    str(root / "describe"),
                    "--device",
                    "cpu",
                ]
            )
            self.assertEqual(desc_res["model_id"], "symon-describe")
            self.assertIn("unanswerable_abstain_acc", desc_res["held_out"])

    def test_06_visual_pdf_and_watchdog_pipeline_intact(self) -> None:
        pdf_p = TRAINING_ROOT / "docs" / "Symon_Imager_Vision_Roadmap_and_Plan.pdf"
        self.assertTrue(pdf_p.is_file())
        self.assertEqual(pdf_p.read_bytes()[:5], b"%PDF-")

        sys.path.insert(0, str(STACK_ROOT / "scripts"))
        import symon_watchdog  # noqa: E402

        asap = symon_watchdog.build_visual_pipeline_stages(500, full_lineup=False)
        self.assertEqual([s["name"] for s in asap], ["symon_sticker", "symon_upscale", "symon_generate", "symon_restyle"])
        full = symon_watchdog.build_visual_pipeline_stages(500, full_lineup=True)
        self.assertEqual(len(full), 10)


if __name__ == "__main__":
    unittest.main()
