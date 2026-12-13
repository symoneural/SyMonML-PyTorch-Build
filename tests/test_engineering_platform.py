#!/usr/bin/env python3
"""Automated regression suite for SymonStack Engineering Platform assets & Admin RBAC."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class EngineeringPlatformAssetsTests(unittest.TestCase):
    def test_capability_registry_has_100_plus_verified_entries(self) -> None:
        reg = json.loads((REPO_ROOT / "docs" / "CAPABILITY-REGISTRY.json").read_text(encoding="utf-8"))
        caps = reg.get("capabilities", [])
        self.assertGreaterEqual(len(caps), 100)
        required_keys = {
            "id", "name", "division", "purpose", "official_source_and_docs",
            "current_version_and_pin", "kind", "authentication_requirements",
            "required_permissions_and_data_access", "licensing_and_commercial_eligibility",
            "cost_and_resource_requirements", "existing_installation_status",
            "environment_compatibility", "authorization_class", "recommended_priority",
            "install_and_auth_procedure", "verification_status",
        }
        for c in caps:
            self.assertTrue(required_keys.issubset(c.keys()), f"Missing fields in {c.get('id')}")
            for k in required_keys:
                self.assertTrue(str(c[k]).strip(), f"Empty {k} in {c.get('id')}")

    def test_preflight_passes_and_factory_scaffold_dry_run_works(self) -> None:
        pre = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "engineering_preflight.py"), "--json"],
            capture_output=True, text=True,
        )
        self.assertEqual(pre.returncode, 0, pre.stdout + pre.stderr)
        data = json.loads(pre.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["failed"], 0)

        with tempfile.TemporaryDirectory() as td:
            scaf = subprocess.run(
                [sys.executable, str(REPO_ROOT / "platform" / "factory" / "scaffold.py"),
                 "--archetype", "backend-service", "--name", "demo-pilot", "--out", td, "--dry-run"],
                capture_output=True, text=True,
            )
            self.assertEqual(scaf.returncode, 0, scaf.stderr)
            out = json.loads(scaf.stdout)
            self.assertTrue(out["dry_run"])
            self.assertEqual(out["manifest"]["auto_publish"], False)


class EngineeringAdminApiTests(unittest.TestCase):
    def test_admin_engineering_overview_rbac(self) -> None:
        with mock.patch.dict(os.environ, {"SYMON_AUTOLOAD": "0", "SYMON_REQUIRE_AUTH": "1"}):
            from engine.api.hooks.auth_hook import AuthAccessHook
            from engine.api import app as api_module

            prev_req_auth = getattr(api_module, "REQUIRE_AUTH_ENV", False)
            api_module.REQUIRE_AUTH_ENV = True
            with tempfile.TemporaryDirectory() as td:
                old_auth = api_module.auth_hook
                api_module.auth_hook = AuthAccessHook(db_path=Path(td) / "auth.sqlite3")
                try:
                    api_module.auth_hook.create_user("cust@example.com", role="customer", password="Password123!")
                    api_module.auth_hook.create_user("owner@example.com", role="owner", password="Password123!")

                    anon = TestClient(api_module.app)
                    cust = TestClient(api_module.app)
                    owner = TestClient(api_module.app)
                    try:
                        self.assertEqual(anon.get("/api/admin/engineering/overview").status_code, 401)
                        self.assertEqual(cust.post("/api/auth/login", json={"email": "cust@example.com", "password": "Password123!"}).status_code, 200)
                        self.assertEqual(cust.get("/api/admin/engineering/overview").status_code, 403)

                        self.assertEqual(owner.post("/api/auth/login", json={"email": "owner@example.com", "password": "Password123!"}).status_code, 200)
                        res = owner.get("/api/admin/engineering/overview")
                        self.assertEqual(res.status_code, 200)
                        body = res.json()
                        self.assertTrue(body["ok"])
                        self.assertGreaterEqual(body["capabilities"]["total"], 100)
                        self.assertEqual(body["agents"]["count"], 23)
                        self.assertEqual(body["skills"]["count"], 20)
                        self.assertEqual(body["app_factory"]["archetypes"], 12)
                        self.assertEqual(body["models"]["production_baseline"], "symon-27b")
                        self.assertFalse(body["separation_policy"]["auto_publish"])
                    finally:
                        anon.close()
                        cust.close()
                        owner.close()
                finally:
                    api_module.auth_hook = old_auth
                    api_module.REQUIRE_AUTH_ENV = prev_req_auth


if __name__ == "__main__":
    unittest.main(verbosity=2)
