#!/usr/bin/env python3
"""Tests for Apple Universal Links (/.well-known/apple-app-site-association) & SymonControl entitlements."""
from __future__ import annotations

import os
import plistlib
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from portal import flask_app  # noqa: E402


class AppleUniversalLinksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = flask_app.app.test_client()

    def test_aasa_is_404_until_a_real_team_id_is_configured(self) -> None:
        for value in (None, "", "REPLACE_WITH_APPLE_TEAM_ID", "abc", "ABCDE1234!"):
            env = {k: v for k, v in os.environ.items() if k != "SYMON_APPLE_TEAM_ID"}
            if value is not None:
                env["SYMON_APPLE_TEAM_ID"] = value
            with mock.patch.dict(os.environ, env, clear=True):
                resp = self.client.get("/.well-known/apple-app-site-association")
            self.assertEqual(resp.status_code, 404, value)
            self.assertNotIn(b"appIDs", resp.data)

    def test_aasa_served_as_json_for_share_only_without_auth(self) -> None:
        with mock.patch.object(flask_app, "REQUIRE_AUTH_ENV", True), \
                mock.patch.dict(os.environ, {"SYMON_APPLE_TEAM_ID": "ABCDE12345"}):
            resp = self.client.get("/.well-known/apple-app-site-association")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "application/json")
        self.assertIn("nosniff", resp.headers.get("X-Content-Type-Options", ""))

        doc = resp.get_json()
        self.assertIn("applinks", doc)
        details = doc["applinks"]["details"]
        self.assertEqual(len(details), 1)
        entry = details[0]
        self.assertEqual(entry["appIDs"], ["ABCDE12345.com.symonsays.control"])
        components = entry["components"]
        self.assertEqual([c["/"] for c in components], ["/share/*"])

    def test_aasa_honors_team_id_and_bundle_id_env_overrides(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "SYMON_APPLE_TEAM_ID": "ABCDE12345",
                "SYMON_AASA_BUNDLE_IDS": "com.symonsays.control,com.symonsays.symoneural",
            },
            clear=False,
        ):
            resp = self.client.get("/.well-known/apple-app-site-association")
        self.assertEqual(resp.status_code, 200)
        doc = resp.get_json()
        self.assertEqual(
            doc["applinks"]["details"][0]["appIDs"],
            ["ABCDE12345.com.symonsays.control", "ABCDE12345.com.symonsays.symoneural"],
        )
        self.assertEqual([c["/"] for c in doc["applinks"]["details"][0]["components"]], ["/share/*"])

    def test_symoncontrol_entitlements_and_xtool_yml_wiring(self) -> None:
        ent_path = REPO_ROOT / "portal" / "app" / "apple" / "SymonControl" / "SymonControl.entitlements"
        self.assertTrue(ent_path.is_file(), f"Missing entitlements file: {ent_path}")
        with ent_path.open("rb") as fh:
            ent = plistlib.load(fh)
        self.assertEqual(ent.get("com.apple.developer.associated-domains"), ["applinks:symoneural.com"])

        xtool_yml = (REPO_ROOT / "portal" / "app" / "apple" / "SymonControl" / "xtool.yml").read_text(encoding="utf-8")
        self.assertIn("bundleID: com.symonsays.control", xtool_yml)
        self.assertIn("entitlementsPath: SymonControl.entitlements", xtool_yml)


if __name__ == "__main__":
    unittest.main()
