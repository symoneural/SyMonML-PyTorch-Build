#!/usr/bin/env python3
"""Public GPU status endpoint used by the chat sidebar card.

Verifies: no auth required, only display-safe fields (no UUID / PCI bus id / hostname / processes),
a single nvidia-smi call per cache window, graceful `ok: false` when nvidia-smi fails, and no
CUDA initialization in the API process.
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import engine.api.hooks.telemetry_hook as telemetry  # noqa: E402

_CSV = "NVIDIA GeForce RTX 5070 Ti, 615.71.10, 15465, 16303, 37, 61, 182.40, 330.00, 2700, 14001, 41, 5, 16\n"
_ALLOWED = {
    "ok", "sampled_at", "name", "driver", "vram_used_mib", "vram_total_mib", "util_pct", "temp_c",
    "power_w", "power_limit_w", "sm_clock_mhz", "mem_clock_mhz", "fan_pct", "pcie_gen", "pcie_width",
}


class PublicGpuStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        telemetry._public_gpu_cache.update({"at": 0.0, "data": None})
        os.environ.setdefault("SYMON_AUTOLOAD", "0")
        from engine.api import app as api_module  # noqa: E402

        self.client = TestClient(api_module.app)

    def tearDown(self) -> None:
        self.client.close()
        telemetry._public_gpu_cache.update({"at": 0.0, "data": None})

    def test_public_safe_fields_and_cache(self) -> None:
        done = subprocess.CompletedProcess(args=[], returncode=0, stdout=_CSV, stderr="")
        with mock.patch.object(telemetry.subprocess, "run", return_value=done) as run:
            r1 = self.client.get("/api/public/gpu-status")
            r2 = self.client.get("/api/public/gpu-status")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.headers.get("cache-control"), "no-store")
        body = r1.json()
        self.assertTrue(body["ok"])
        self.assertEqual(set(body) - _ALLOWED, set())
        self.assertEqual(body["name"], "RTX 5070 Ti")
        self.assertEqual((body["vram_used_mib"], body["vram_total_mib"], body["temp_c"]), (15465, 16303, 61))
        self.assertEqual((body["pcie_gen"], body["pcie_width"]), (5, 16))
        self.assertEqual(r2.json(), body)
        self.assertEqual(run.call_count, 1)  # second request served from the 2 s cache
        query = run.call_args.args[0][1]
        for forbidden in ("uuid", "pci.bus_id", "serial"):
            self.assertNotIn(forbidden, query)

    def test_nvidia_smi_failure_reports_offline(self) -> None:
        with mock.patch.object(telemetry.subprocess, "run", side_effect=FileNotFoundError("nvidia-smi")):
            body = self.client.get("/api/public/gpu-status").json()
        self.assertFalse(body["ok"])
        self.assertEqual(set(body), {"ok", "sampled_at"})

    def test_snapshot_never_initializes_cuda(self) -> None:
        if telemetry.torch is None:
            self.skipTest("torch not installed")
        done = subprocess.CompletedProcess(args=[], returncode=0, stdout=_CSV, stderr="")
        with mock.patch.object(telemetry.subprocess, "run", return_value=done):
            telemetry.public_gpu_snapshot()
        self.assertFalse(telemetry.torch.cuda.is_initialized())


if __name__ == "__main__":
    unittest.main()
