#!/usr/bin/env python3
"""
tests/test_symoncloud_storage.py
================================
Offline verification for SymonCloud 30 TB storage guardrails (`scripts/symoncloud_storage.sh`)
and unified iOS portfolio installer preflight (`scripts/install_ios_portfolio.sh --check`).
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLOUD_SCRIPT = REPO_ROOT / "scripts" / "symoncloud_storage.sh"
IOS_INSTALLER = REPO_ROOT / "scripts" / "install_ios_portfolio.sh"


class SymonCloudStorageGuardTests(unittest.TestCase):
    def test_disk_threshold_guard_pauses_when_min_free_unmet(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            pause_file = Path(td) / "symoncloud.paused"
            env = {
                **os.environ,
                "SYMONCLOUD_MIN_FREE_HOME_GB": "9999999",
                "SYMONCLOUD_PAUSE_FILE": str(pause_file),
            }
            res = subprocess.run(
                ["bash", str(CLOUD_SCRIPT), "guard"],
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(res.returncode, 75)
            self.assertTrue(pause_file.is_file())
            self.assertIn("PAUSED:", res.stderr)

            # Once threshold returns to normal, guard clears pause file
            env_ok = {
                **os.environ,
                "SYMONCLOUD_MIN_FREE_HOME_GB": "1",
                "SYMONCLOUD_MIN_FREE_ROOT_GB": "1",
                "SYMONCLOUD_MIN_FREE_TMP_GB": "1",
                "SYMONCLOUD_MIN_FREE_CACHE_GB": "1",
                "SYMONCLOUD_PAUSE_FILE": str(pause_file),
            }
            res_ok = subprocess.run(
                ["bash", str(CLOUD_SCRIPT), "guard"],
                capture_output=True,
                text=True,
                env=env_ok,
            )
            self.assertEqual(res_ok.returncode, 0)
            self.assertFalse(pause_file.exists())

    def test_secret_and_production_exclusion_guards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            secret_file = Path(td) / "AuthKey_TEST123.p8"
            secret_file.write_text("secret", encoding="utf-8")
            res = subprocess.run(
                [
                    "bash",
                    str(CLOUD_SCRIPT),
                    "push",
                    "--category",
                    "apps/apple",
                    "--project",
                    "TestApp",
                    "--version",
                    "v1",
                    "--src",
                    str(secret_file),
                    "--dry-run",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("SECURITY BLOCK", res.stderr)

            prod_res = subprocess.run(
                [
                    "bash",
                    str(CLOUD_SCRIPT),
                    "push",
                    "--category",
                    "reports/test-and-audit",
                    "--project",
                    "Prod",
                    "--version",
                    "v1",
                    "--src",
                    "/etc/caddy/Caddyfile",
                    "--dry-run",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(prod_res.returncode, 0)
            self.assertIn("PRODUCTION EXCLUSION", prod_res.stderr)


class IosPortfolioInstallerCheckTests(unittest.TestCase):
    def test_installer_offline_check_validates_signed_ipas_and_skips(self) -> None:
        signed_dir = Path("/home/google/SymonBuilds/signed")
        if not (signed_dir / "SyMoNeuRaL.ipa").is_file():
            self.skipTest("Signed IPAs not present in /home/google/SymonBuilds/signed")
        res = subprocess.run(
            ["bash", str(IOS_INSTALLER), "--check"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr + "\n" + res.stdout)
        self.assertIn("VALID: SyMoNeuRaL.ipa", res.stdout)
        self.assertIn("VALID: RavenCalc.ipa", res.stdout)
        self.assertIn("VALID: SymonControl-candidate.ipa", res.stdout)
        self.assertIn("SymonSays", res.stdout)
        self.assertIn("SymonRemix", res.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
