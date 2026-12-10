#!/usr/bin/env python3
"""Real-entry-point SIGINT test for training/engines/transformer_torch/train_bin.py.

Spawns train_bin.py as a subprocess against a disposable tmpdir — isolated
train.bin/val.bin, isolated checkpoint dir with pre-seeded latest.pt +
latest.pt.prev, CPU-only (SYMON_TRAIN_FORCE_CPU=1, CUDA_VISIBLE_DEVICES="")
so the running GPU trainer is never touched. Waits for the subprocess to
log actual training progress, then sends SIGINT to THAT subprocess ONLY
(by PID, not by pattern). Verifies:

  * latest.pt and latest.pt.prev are byte-identical before and after.
  * No new .pt / .gguf / .safetensors files are produced outside the
    checkpoint dir — the pipeline does not advance to SFT or export.
  * The subprocess's SIGINT handler prints the "NOT saving" message.
  * The subprocess exits cleanly (return code <= 130 is accepted;
    130 = 128 + SIGINT).

Garrett's running trainer (PID 65364 at the time of writing) is left
completely alone — this test spawns its own Python, uses its own PID,
and sends SIGINT only to that PID.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import torch

REPO_ROOT = Path(__file__).resolve().parent.parent
TRAIN_DIR = REPO_ROOT / "training" / "engines" / "transformer_torch"
TRAIN_SCRIPT = TRAIN_DIR / "train_bin.py"

if str(TRAIN_DIR) not in sys.path:
    sys.path.insert(0, str(TRAIN_DIR))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _tiny_model_config() -> dict:
    """Minimum valid ModelConfig that matches tiktoken GPT-2 vocab.

    Vocab size must be the padded 50304 so the token embedding covers every
    id tiktoken gpt2 can emit. Everything else goes as small as the class
    invariants allow: n_heads == n_kv_heads == 1, d_model multiple of n_heads,
    d_ff tiny, context_len tiny.
    """
    from config_322m import ModelConfig  # type: ignore
    return ModelConfig(
        vocab_size=50304,
        context_len=32,
        d_model=16,
        n_layers=1,
        n_heads=1,
        n_kv_heads=1,
        d_ff=32,
        rope_theta=10_000.0,
        dropout=0.0,
        use_qk_norm=True,
        use_grad_checkpoint=False,
    ).to_dict()


class TrainBinSigintTests(unittest.TestCase):
    """End-to-end: real train_bin.py entry point, SIGINT, no checkpoint
    mutation, no SFT/export progression."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="trainbin-sigint-")
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "data"
        self.ckpt_dir = self.tmp / "checkpoints"
        self.log_dir = self.tmp / "runs"
        self.data_dir.mkdir(parents=True)
        self.ckpt_dir.mkdir(parents=True)
        self.log_dir.mkdir(parents=True)

        # Disposable uint16 token data — enough for many steps.
        rng = np.random.RandomState(1337)
        for name, n in [("train.bin", 20_000), ("val.bin", 4_000)]:
            tokens = rng.randint(0, 50257, size=n, dtype=np.uint16)
            (self.data_dir / name).write_bytes(tokens.tobytes())

        # Pre-seed latest.pt + latest.pt.prev with a tiny real-shape checkpoint.
        # Use the production save_latest_checkpoint path so verify + prev-move
        # are exercised; the resulting files are what the subprocess will read.
        self._seed_checkpoints()

        self.latest = self.ckpt_dir / "latest.pt"
        self.prev = self.ckpt_dir / "latest.pt.prev"
        self.sha_latest_before = _sha256(self.latest)
        self.sha_prev_before = _sha256(self.prev)
        self.assertTrue(self.sha_latest_before, "latest.pt not seeded")
        self.assertTrue(self.sha_prev_before, "latest.pt.prev not seeded")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _seed_checkpoints(self) -> None:
        saved_path = list(sys.path)
        saved_mods = {
            k: sys.modules.pop(k)
            for k in ("config_322m", "transformer_322m", "train_bin")
            if k in sys.modules
        }
        sys.path.insert(0, str(TRAIN_DIR))
        try:
            import train_bin  # type: ignore
            from transformer_322m import ModernTransformerLM  # type: ignore
            from config_322m import ModelConfig, TrainConfig  # type: ignore
        finally:
            sys.path[:] = saved_path
            for k, v in saved_mods.items():
                sys.modules[k] = v

        mcfg_dict = _tiny_model_config()
        mcfg = ModelConfig.from_dict(mcfg_dict)
        model = ModernTransformerLM(mcfg)
        model.train()  # grad tracking so optimizer.state populates
        # Match train_bin.py's two-param-group AdamW shape exactly, otherwise
        # load_state_dict on resume raises "different number of parameter groups".
        decay_params = [p for p in model.parameters() if p.dim() >= 2]
        nodecay_params = [p for p in model.parameters() if p.dim() < 2]
        optimizer = torch.optim.AdamW(
            [
                {"params": decay_params, "weight_decay": 0.1},
                {"params": nodecay_params, "weight_decay": 0.0},
            ],
            lr=1e-3,
            betas=(0.9, 0.95),
            fused=False,  # CPU seed
        )
        # One fake step so AdamW state is populated.
        x = torch.randint(0, 50304, (1, mcfg.context_len), dtype=torch.long)
        y = torch.randint(0, 50304, (1, mcfg.context_len), dtype=torch.long)
        _, loss, _ = model(x, y)
        loss.backward()
        optimizer.step()
        optimizer.zero_grad()
        tcfg = TrainConfig()
        latest = self.ckpt_dir / "latest.pt"
        # First save → latest=step 100; no .prev yet
        train_bin.save_latest_checkpoint(latest, model, optimizer, mcfg, tcfg, 100, 9.99, 3200)
        # Second save → .prev=step 100, latest=step 200
        train_bin.save_latest_checkpoint(latest, model, optimizer, mcfg, tcfg, 200, 9.50, 6400)

    def _launch_subprocess(self) -> subprocess.Popen:
        env = os.environ.copy()
        env["SYMON_TRAIN_FORCE_CPU"] = "1"
        env["CUDA_VISIBLE_DEVICES"] = ""
        # Don't inherit a venv path that might not have torch installed under
        # the subprocess interpreter; use the same python that ran this test.
        cmd = [
            sys.executable, "-u", str(TRAIN_SCRIPT),
            "--resume",
            "--data-dir", str(self.data_dir),
            "--checkpoint-dir", str(self.ckpt_dir),
            "--log-dir", str(self.log_dir),
            "--max-steps", "50_000",
            "--save-every", "40_000",       # large → won't fire during the test
            "--eval-every", "40_000",       # large → no eval during the test
            "--warmup-steps", "2",
            "--decay-steps", "10",
            "--micro-batch", "1",
            "--grad-accum", "1",
            "--context-len", "32",
            "--no-compile",
            "--preview-prompt", "disposable test",
            "--max-vram-gb", "999.0",       # CPU has no VRAM cap
        ]
        # Pipe stdout so we can watch for a "step N" line; use its own session
        # so our own Ctrl+C can't accidentally reach it from the test driver.
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(TRAIN_DIR),
            text=True,
            bufsize=1,
            start_new_session=True,
        )
        return proc

    def _wait_for_progress_line(self, proc: subprocess.Popen, pattern: str, timeout_s: float) -> list[str]:
        """Read stdout until we see a line containing `pattern`. Returns every
        line read so far. Fails the test if the process exits early or the
        timeout is reached."""
        lines: list[str] = []
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                lines.extend(proc.stdout.read().splitlines())
                self.fail(
                    f"subprocess exited early (rc={proc.returncode}) before emitting '{pattern}':\n"
                    + "\n".join(lines[-40:])
                )
            line = proc.stdout.readline()
            if not line:
                time.sleep(0.05)
                continue
            lines.append(line.rstrip())
            if pattern in line:
                return lines
        self.fail(
            f"timed out after {timeout_s:.0f}s waiting for '{pattern}'. "
            f"Last lines:\n" + "\n".join(lines[-30:])
        )

    # ---- T1 ------------------------------------------------------------
    def test_real_entry_point_sigint_leaves_checkpoints_unchanged(self) -> None:
        proc = self._launch_subprocess()
        subprocess_pid = proc.pid
        self.assertNotEqual(subprocess_pid, os.getpid(), "sanity: subprocess PID is distinct")
        try:
            # Wait for the training loop to actually make forward progress.
            # Use "loss " as the marker — it only appears in the step-progress
            # print inside the training loop, not in resume info lines like
            # "Loaded step 200". If we send SIGINT before the try block runs,
            # the except KeyboardInterrupt branch never executes and the
            # "NOT saving" assertion would be misleading. Reaching an
            # in-loop line proves we're inside the try block.
            lines = self._wait_for_progress_line(proc, "loss ", timeout_s=300.0)
            self.assertTrue(any("Resuming from" in ln for ln in lines),
                            "subprocess did not resume from the seeded latest.pt")

            # Send SIGINT ONLY to this subprocess PID. Do NOT pgrep.
            os.kill(subprocess_pid, signal.SIGINT)

            # Collect remaining output, with a generous timeout for the handler
            # to print its NOT-saving message and the process to exit.
            try:
                remaining_stdout, _ = proc.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=10)
                self.fail("subprocess did not exit within 60s of SIGINT")
            full_output = "\n".join(lines) + "\n" + remaining_stdout

            # Exit code MUST be exactly 130 (128 + SIGINT). Exiting 0 would
            # make a pipeline wrapper with `set -e` treat the interrupt as a
            # successful training stage and advance to SFT / export; exiting
            # with any other non-zero would still be caught by `set -e` but
            # would mis-report the cause.
            self.assertEqual(
                proc.returncode, 130,
                f"handled SIGINT must exit 130, got {proc.returncode}; last output:\n{full_output[-1500:]}"
            )

            # The NEW handler's message MUST appear; the old one ("Saving safe
            # resumable checkpoint...") MUST NOT.
            self.assertIn("NOT saving", full_output,
                          "handler should print the 'NOT saving' message")
            self.assertNotIn("Saving safe resumable checkpoint", full_output,
                             "old handler message leaked back in; save-on-SIGINT regression")

            # latest.pt and latest.pt.prev are byte-identical to pre-launch.
            self.assertEqual(_sha256(self.latest), self.sha_latest_before,
                             "latest.pt was modified across the SIGINT handler")
            self.assertEqual(_sha256(self.prev), self.sha_prev_before,
                             "latest.pt.prev was modified across the SIGINT handler")

            # No leftover .pt.tmp
            self.assertFalse((self.ckpt_dir / "latest.pt.tmp").exists(),
                             "orphan .pt.tmp left on disk")

            # No files looking like SFT or export artifacts anywhere under tmp.
            # (The real SFT/export paths live elsewhere in the repo, but a
            # regression that spawns them would write SOMEWHERE — the only
            # writable prefix the subprocess has is our tmpdir.)
            sft_or_export_hits: list[str] = []
            for p in self.tmp.rglob("*"):
                if not p.is_file():
                    continue
                name = p.name.lower()
                rel = str(p.relative_to(self.tmp))
                # Allow everything in the pre-seeded checkpoint dir + data dir
                # + the TB event files in log_dir.
                if rel.startswith(("data/", "checkpoints/", "runs/")):
                    # Still flag any suspicious extras in checkpoints/
                    if rel.startswith("checkpoints/") and name not in ("latest.pt", "latest.pt.prev"):
                        sft_or_export_hits.append(f"extra ckpt: {rel}")
                    continue
                if name.endswith((".pt", ".gguf", ".safetensors")) or "sft" in rel or "export" in rel:
                    sft_or_export_hits.append(f"sft/export: {rel}")
            self.assertEqual(sft_or_export_hits, [],
                             f"unexpected SFT/export/ckpt artifacts: {sft_or_export_hits}")

        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
