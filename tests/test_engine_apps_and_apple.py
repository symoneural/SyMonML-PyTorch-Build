"""Integration tests for engine/app/* FastAPI routers and portal/app/apple/* cleanliness."""
from __future__ import annotations

import os
import pathlib
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
APPLE_ROOT = REPO_ROOT / "portal" / "app" / "apple"


class TestEngineAppsIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._env_patch = patch.dict(os.environ, {"SYMON_AUTOLOAD": "0", "SYMON_REQUIRE_AUTH": "0"})
        cls._env_patch.start()
        from engine.api import app as api_module

        cls._api_module = api_module
        cls._prev_req_auth = getattr(api_module, "REQUIRE_AUTH_ENV", False)
        api_module.REQUIRE_AUTH_ENV = False
        cls.client = TestClient(api_module.app)

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            cls.client.close()
        finally:
            cls._api_module.REQUIRE_AUTH_ENV = cls._prev_req_auth
            cls._env_patch.stop()

    def test_apps_catalog_lists_all_six_surfaces(self) -> None:
        resp = self.client.get("/api/apps")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["count"], 6)
        self.assertEqual(body["theme"]["endpoint"], "/api/apps/theme.css")
        self.assertEqual(body["theme"]["tokens"]["bg"], "#171715")
        self.assertEqual(set(body["portfolio"].keys()), set(body["apps"].keys()))
        self.assertEqual(
            set(body["apps"].keys()),
            {"ravencalc", "sigils", "streamer", "voice", "live", "remix"},
        )
        self.assertTrue(body["apps"]["ravencalc"]["ready"])
        self.assertEqual(body["apps"]["remix"]["state"], "pending_license_confirmation")

        theme_css = self.client.get("/api/apps/theme.css")
        self.assertEqual(theme_css.status_code, 200)
        self.assertIn("text/css", theme_css.headers["content-type"])
        self.assertIn("--symon-bg: #171715;", theme_css.text)
        self.assertIn("--symon-green: #2dbe60;", theme_css.text)

    def test_ravencalc_compute_and_wide_int_guard(self) -> None:
        ok = self.client.post(
            "/api/ravencalc/compute",
            json={
                "operation": "differentiate",
                "expression": "x**3*sin(x)",
                "variable": "x",
                "steps": True,
            },
        )
        self.assertEqual(ok.status_code, 200, ok.text)
        data = ok.json()
        self.assertTrue(data["ok"])
        self.assertIn("3*x**2*sin(x)", data["result"]["text"])
        self.assertTrue(data["derivation"]["rounds"])

        wide = self.client.post(
            "/api/ravencalc/compute",
            json={"operation": "evaluate", "expression": "2**100000", "steps": False},
        )
        self.assertEqual(wide.status_code, 400)

    def test_sigils_voice_streamer_live_and_remix_endpoints(self) -> None:
        sig = self.client.get("/api/sigils/state")
        self.assertEqual(sig.status_code, 200)
        self.assertEqual(sig.json()["schema"], "sigil/state/v1")

        # Voice is fail-closed 503 when disabled
        v_off = self.client.get("/api/voice/state")
        self.assertEqual(v_off.status_code, 503)

        # Streamer state is mounted (guide filtering + HLS slot telemetry)
        st_state = self.client.get("/api/streamer/state")
        self.assertEqual(st_state.status_code, 200)
        self.assertIsInstance(st_state.json()["ffmpeg"], bool)
        self.assertIn("max_sessions", st_state.json())

        live = self.client.get("/api/live/state")
        self.assertEqual(live.status_code, 200)
        self.assertIn("obs", live.json())

        # Remix held gated unless SYMON_REMIX_ENABLED=1
        with patch.dict(os.environ, {"SYMON_REMIX_ENABLED": ""}, clear=False):
            rx_state = self.client.get("/api/remix/state")
            self.assertEqual(rx_state.status_code, 200)
            self.assertEqual(rx_state.json()["state"], "pending_license_confirmation")
            rx_health = self.client.get("/api/remix/health")
            self.assertEqual(rx_health.status_code, 200)
            self.assertFalse(rx_health.json()["ok"])
            rx_parse = self.client.post("/api/remix/parse-tracklist", json={"raw_reply": '[{"artist":"A","track":"B"}]'})
            self.assertEqual(rx_parse.status_code, 503)

        with patch.dict(os.environ, {"SYMON_REMIX_ENABLED": "1"}, clear=False):
            rx_health_on = self.client.get("/api/remix/health")
            self.assertEqual(rx_health_on.status_code, 200)
            self.assertTrue(rx_health_on.json()["ok"])
            rx_parse_on = self.client.post("/api/remix/parse-tracklist", json={"raw_reply": '[{"artist":"A","track":"B"}]'})
            self.assertEqual(rx_parse_on.status_code, 200)
            self.assertEqual(rx_parse_on.json()["count"], 1)


class TestAppleWorkspaceCleanliness(unittest.TestCase):
    def test_apple_packages_present_and_free_of_sdk_or_build_artifacts(self) -> None:
        expected = {
            "SymonKit/Package.swift",
            "SymonKit/Sources/SymonKit/SymonPalette.swift",
            "Symoneural/Package.swift",
            "Symoneural/Info.plist",
            "Symoneural/PrivacyInfo.xcprivacy",
            "Symoneural/Sources/Symoneural/SyMoNeuRaLApp.swift",
            "Symoneural/Sources/Symoneural/ContentView.swift",
            "SymonControl/Package.swift",
            "SymonControl/PrivacyInfo.xcprivacy",
            "SymonControl/Sources/SymonControl/AdminConsoleTabView.swift",
            "RavenCalc/Package.swift",
            "RavenCalc/Sources/RavenCalc/RavenCalcRootView.swift",
            "SymonSays/Package.swift",
            "SymonSays/Sources/symonsays/ContentView.swift",
            "SymoNeuralTVRestream/Package.swift",
            "SymoNeuralTVRestream/Sources/SymoNeuralTVRestream/main.swift",
        }
        for rel in expected:
            self.assertTrue((APPLE_ROOT / rel).is_file(), f"missing {rel}")

        forbidden_parts = {".build", ".xtool-tmp", ".swiftpm", "darwin.artifactbundle", "iPhoneOS"}
        for path in APPLE_ROOT.rglob("*"):
            self.assertFalse(
                any(part in forbidden_parts or part.endswith(".xip") or part.endswith(".ipa") for part in path.parts),
                f"forbidden Apple build/SDK artifact in repo: {path}",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
