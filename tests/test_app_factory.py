#!/usr/bin/env python3
"""Regression & reliability tests for the Autonomous Symon Apple App Factory."""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for _p in (REPO_ROOT, API_DIR, SCRIPTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


class AppFactoryDaemonAndQueueTests(unittest.TestCase):
    def test_lock_prevents_overlapping_workers(self) -> None:
        import symon_app_factory as saf

        with tempfile.TemporaryDirectory() as td:
            lock_path = Path(td) / "test.lock"
            with open(lock_path, "w", encoding="utf-8") as fd:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    with patch.object(saf, "LOCK_FILE", lock_path), patch.object(saf, "BUILD_ROOT", Path(td)):
                        rc = saf.run_cycle(allow_agent=False)
                    self.assertEqual(rc, 0)
                finally:
                    fcntl.flock(fd, fcntl.LOCK_UN)

    def test_pause_resume_control_and_install_queue_sync(self) -> None:
        import symon_app_factory as saf

        cat = saf.load_catalog()
        app_ids = [a["id"] for a in cat.get("apps", [])]
        for expected in ("symoneural", "ravencalc", "symoncontrol", "sigilcraft", "specbench", "promptvault"):
            self.assertIn(expected, app_ids)

        qpath = REPO_ROOT / "platform" / "factory" / "ios-install-queue.json"
        self.assertTrue(qpath.is_file())
        qdoc = json.loads(qpath.read_text(encoding="utf-8"))
        q_ids = {a["id"] for a in qdoc.get("apps", [])}
        self.assertIn("sigilcraft", q_ids)
        self.assertIn("specbench", q_ids)

        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            with patch.object(saf, "BUILD_ROOT", tdp), \
                 patch.object(saf, "STATE_DIR", tdp / "state"), \
                 patch.object(saf, "LOGS_DIR", tdp / "logs"), \
                 patch.object(saf, "ARCHIVES_DIR", tdp / "archives"), \
                 patch.object(saf, "CONTROL_FILE", tdp / "state" / "control.json"), \
                 patch.object(saf, "RUNTIME_STATUS_FILE", tdp / "state" / "runtime-status.json"), \
                 patch.object(saf, "DASHBOARD_PATH", tdp / "APP-FACTORY-DASHBOARD.md"), \
                 patch.object(saf, "INSTALL_QUEUE_PATH", tdp / "ios-install-queue.json"), \
                 patch.object(saf, "STATE_DB", tdp / "state" / "factory.sqlite3"), \
                 patch.object(saf, "LOCK_FILE", tdp / "factory.lock"):
                saf.save_control("paused", "unit test pause")
                rc = saf.run_cycle(allow_agent=False)
                self.assertEqual(rc, 0)
                conn = saf.init_db()
                row = conn.execute("SELECT outcome FROM runs ORDER BY id DESC LIMIT 1").fetchone()
                conn.close()
                self.assertIsNotNone(row)
                self.assertEqual(row[0], "paused")

    def test_ipa_installer_validates_all_six_signed_apps(self) -> None:
        signed_dir = Path("/home/google/SymonBuilds/signed")
        for req in ("SyMoNeuRaL.ipa", "RavenCalc.ipa", "SigilCraft.ipa", "SpecBench.ipa", "PromptVault.ipa", "SymonControl-candidate.ipa"):
            self.assertTrue((signed_dir / req).is_file(), f"Missing staged signed IPA: {req}")

        res = subprocess.run(
            ["bash", str(REPO_ROOT / "scripts" / "install_ios_portfolio.sh"), "--check"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr + "\n" + res.stdout)
        self.assertIn("VALID: SyMoNeuRaL.ipa", res.stdout)
        self.assertIn("VALID: RavenCalc.ipa", res.stdout)
        self.assertIn("VALID: SigilCraft.ipa", res.stdout)
        self.assertIn("VALID: SpecBench.ipa", res.stdout)
        self.assertIn("VALID: PromptVault.ipa", res.stdout)
        self.assertIn("VALID: SymonControl-candidate.ipa", res.stdout)

    def test_engineering_overview_exposes_app_factory_catalog_for_admin(self) -> None:
        with patch.dict(os.environ, {"SYMON_AUTOLOAD": "0", "SYMON_REQUIRE_AUTH": "1"}):
            from engine.api.hooks.auth_hook import AuthAccessHook
            from engine.api import app as api_app

            prev_req_auth = getattr(api_app, "REQUIRE_AUTH_ENV", False)
            api_app.REQUIRE_AUTH_ENV = True
            with tempfile.TemporaryDirectory() as td:
                old_auth = api_app.auth_hook
                api_app.auth_hook = AuthAccessHook(db_path=Path(td) / "auth.sqlite3")
                try:
                    api_app.auth_hook.create_user("owner@example.com", role="owner", password="Password123!")
                    client = TestClient(api_app.app)
                    try:
                        self.assertEqual(client.post("/api/auth/login", json={"email": "owner@example.com", "password": "Password123!"}).status_code, 200)
                        resp = client.get("/api/admin/engineering/overview")
                        self.assertEqual(resp.status_code, 200)
                        data = resp.json()
                        self.assertIn("apple_app_factory", data)
                        app_ids = {a["id"] for a in data["apple_app_factory"]["apps"]}
                        self.assertIn("sigilcraft", app_ids)
                        self.assertIn("specbench", app_ids)
                    finally:
                        client.close()
                finally:
                    api_app.auth_hook = old_auth
                    api_app.REQUIRE_AUTH_ENV = prev_req_auth


if __name__ == "__main__":
    unittest.main(verbosity=2)
