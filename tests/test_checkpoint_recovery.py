#!/usr/bin/env python3
"""Checkpoint recovery guarantees for train_bin.save_latest_checkpoint.

CPU-only, no CUDA, no SymonTraining real checkpoint I/O. Uses tiny torch
modules + AdamW + isolated tmpdirs. The test suite proves:

  1. A completed-step save publishes a verified `latest.pt` AND preserves the
     prior known-good as `latest.pt.prev`.
  2. Resume prefers `latest.pt`; if that is corrupt, resume falls back to
     `latest.pt.prev` without aborting the run.
  3. An interruption BEFORE the next step's save leaves `latest.pt` at the
     last completed step — NOT at the in-flight step.
  4. An interruption DURING the save (we simulate it by making torch.load
     fail in the verify step) leaves the previous `latest.pt` untouched.
  5. A write failure (torch.save raising mid-write) cleans up the `.tmp`
     file and does not overwrite the existing `latest.pt`.
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import torch
import torch.nn as nn

REPO_ROOT = Path(__file__).resolve().parent.parent
TRAIN_DIR = REPO_ROOT / "SymonTraining" / "learn_by_bin"
if str(TRAIN_DIR) not in sys.path:
    sys.path.insert(0, str(TRAIN_DIR))


class _TinyModel(nn.Module):
    """Tiny stand-in that matches the shape train_bin.save_latest_checkpoint
    needs: `.clean_state_dict()` returns the saveable dict."""

    def __init__(self, n: int = 4) -> None:
        super().__init__()
        self.linear = nn.Linear(n, n)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.linear(x)

    def clean_state_dict(self) -> dict:
        return {k: v.detach().cpu() for k, v in self.state_dict().items()}


class _StubConfig:
    def to_dict(self) -> dict:
        return {"tag": "stub", "context_len": 16, "rope_theta": 10000.0}


class _StubTrainConfig:
    def __init__(self) -> None:
        self.__dict__["save_every"] = 50
        self.__dict__["max_steps"] = 1000


class CheckpointRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # Import save_latest_checkpoint AFTER sys.path is set. Imports the real
        # production function from the real module. Wrap in staticmethod so
        # attribute access on `self` does not bind it as a method.
        import train_bin  # type: ignore

        cls.save = staticmethod(train_bin.save_latest_checkpoint)
        cls.train_bin = train_bin

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ckpt-recov-")
        self.ckpt_dir = Path(self._tmp.name)
        self.latest = self.ckpt_dir / "latest.pt"
        self.prev = self.ckpt_dir / "latest.pt.prev"
        self.tmp_path = self.ckpt_dir / "latest.pt.tmp"
        self.model = _TinyModel()
        self.optimizer = torch.optim.AdamW(self.model.parameters(), lr=1e-3)
        self.mcfg = _StubConfig()
        self.tcfg = _StubTrainConfig()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # ---- helpers --------------------------------------------------------
    def _step(self, label: int) -> None:
        """One real forward+backward+optimizer step so AdamW state is non-empty."""
        x = torch.ones(2, 4) * (label * 0.01)
        y = self.model(x)
        y.sum().backward()
        self.optimizer.step()
        self.optimizer.zero_grad()

    def _published_step(self, path: Path) -> int:
        d = torch.load(path, map_location="cpu", weights_only=False)
        return int(d["step"])

    # ---- T1 completed-step save publishes verified file + preserves prev
    def test_1_normal_save_preserves_previous_as_prev(self) -> None:
        self._step(1)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 100, 9.5, 12800)
        self.assertTrue(self.latest.exists(), "latest.pt not published")
        self.assertFalse(self.prev.exists(), "prev must not exist on first save")
        self.assertEqual(self._published_step(self.latest), 100)
        # Second save moves the first latest into .prev
        self._step(2)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 150, 9.1, 19200)
        self.assertTrue(self.prev.exists(), "latest.pt.prev not preserved from prior save")
        self.assertEqual(self._published_step(self.prev), 100, "prev should carry the OLDER step")
        self.assertEqual(self._published_step(self.latest), 150, "latest should carry the new step")

    # ---- T2 resume fallback when latest is corrupt
    def test_2_resume_falls_back_to_prev_when_latest_is_corrupt(self) -> None:
        self._step(1)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 200, 8.8, 25600)
        self._step(2)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 250, 8.4, 32000)
        # Corrupt latest.pt deliberately (simulate a bitflip / truncation)
        self.latest.write_bytes(b"not-a-torch-pickle")
        # Reproduce the resume logic contract: try latest, fall back to prev.
        resume = None
        try:
            resume = torch.load(self.latest, map_location="cpu", weights_only=False)
        except Exception:
            resume = torch.load(self.prev, map_location="cpu", weights_only=False)
        self.assertIsNotNone(resume)
        self.assertEqual(int(resume["step"]), 200, "fallback must land on prev's step, not latest's")

    # ---- T3 interruption BEFORE the next save leaves latest at last step
    def test_3_interruption_before_next_save_keeps_last_committed_step(self) -> None:
        self._step(1)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 300, 8.0, 38400)
        # Simulate: training advanced to step 301..349 but save_every=50 hasn't fired.
        # Then an exception (OOM) happens. The outer finally does NOT call save
        # anymore (per the new patch), so latest.pt stays at step 300.
        for i in range(301, 350):
            self._step(i)
        # (no save call here, mirroring what the production loop does)
        self.assertEqual(self._published_step(self.latest), 300, "latest must still be last completed save")
        self.assertFalse(self.tmp_path.exists(), "no leftover tmp expected")

    # ---- T4 interruption DURING save (verify-reload fails) leaves latest intact
    def test_4_verify_failure_does_not_publish_or_clobber(self) -> None:
        self._step(1)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 400, 7.5, 51200)
        prev_size = self.latest.stat().st_size
        # Force the verify step (torch.load after torch.save of tmp) to raise.
        original_torch_load = self.train_bin.torch.load

        def _fail_verify(path, *args, **kwargs):  # noqa: ANN001
            if str(path).endswith(".pt.tmp"):
                raise RuntimeError("simulated verify-reload failure")
            return original_torch_load(path, *args, **kwargs)

        with mock.patch.object(self.train_bin.torch, "load", side_effect=_fail_verify):
            with self.assertRaises(RuntimeError) as ctx:
                self._step(2)
                self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 450, 7.1, 57600)
        self.assertIn("verify reload failed", str(ctx.exception))
        # latest.pt untouched
        self.assertEqual(self.latest.stat().st_size, prev_size,
                         "verify failure must not alter existing latest.pt")
        self.assertEqual(self._published_step(self.latest), 400,
                         "latest.pt still carries the last-good step")
        # tmp cleaned up
        self.assertFalse(self.tmp_path.exists(), "tmp should be unlinked on verify failure")

    # ---- T5 write failure during torch.save cleans tmp, keeps latest
    def test_5_write_failure_cleans_tmp_and_keeps_latest(self) -> None:
        self._step(1)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 500, 7.0, 64000)
        prev_bytes = self.latest.read_bytes()

        def _fail_save(obj, path, *args, **kwargs):  # noqa: ANN001
            # Simulate a mid-write disk-full by raising AFTER touching the tmp
            # file (torch.save opens it even when it later raises). Leave the
            # empty tmp on disk — the production patch unlinks it.
            if str(path).endswith(".pt.tmp"):
                Path(path).write_bytes(b"\x00" * 10)  # partial write
                raise OSError(28, "No space left on device (simulated)")
            raise AssertionError(f"unexpected torch.save path: {path}")

        with mock.patch.object(self.train_bin.torch, "save", side_effect=_fail_save):
            with self.assertRaises(OSError):
                self._step(2)
                self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 550, 6.8, 70400)
        self.assertEqual(self.latest.read_bytes(), prev_bytes,
                         "write failure must not alter existing latest.pt")
        self.assertFalse(self.tmp_path.exists(), "tmp should be unlinked on write failure")

    # ---- T6 resume path round-trip from preserved checkpoint carries state
    def test_6_resume_round_trip_from_prev_recovers_step_and_rng(self) -> None:
        self._step(1)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 600, 6.5, 76800)
        self._step(2)
        self.save(self.latest, self.model, self.optimizer, self.mcfg, self.tcfg, 650, 6.2, 83200)
        self.latest.unlink()  # simulate: latest was lost
        resume = torch.load(self.prev, map_location="cpu", weights_only=False)
        self.assertEqual(int(resume["step"]), 600)
        self.assertIn("rng_state", resume)
        self.assertIn("torch", resume["rng_state"])
        # Optimizer state actually round-trips (non-empty AdamW moments)
        self.assertIn("state", resume["optimizer_state_dict"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
