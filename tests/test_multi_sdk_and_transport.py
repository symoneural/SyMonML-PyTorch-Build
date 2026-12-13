#!/usr/bin/env python3
"""Comprehensive regression tests for stdio default policy, runtime stdio<->http switch,
JSON grounding profile endpoints, multimodal schemas, and multi-runtime SDKs."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class MultiSdkAndTransportTests(unittest.TestCase):
    def test_01_transport_switch_api_and_context_profile_redaction(self) -> None:
        from engine.api.hooks.auth_hook import AuthAccessHook
        from engine.api.hooks.transport_switch import get_local_transport, set_local_transport
        from engine.api import app as api_module

        prev = get_local_transport()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        orig_auth = api_module.auth_hook
        api_module.auth_hook = AuthAccessHook(Path(tmp.name) / "auth.sqlite3")
        self.addCleanup(lambda: setattr(api_module, "auth_hook", orig_auth))
        self.addCleanup(lambda: set_local_transport(prev, updated_by="test_cleanup"))

        owner_tok, _ = api_module.auth_hook.register_customer("garrett-test@symoneural.com", "StrongPass!123")
        with api_module.auth_hook._connect() as conn:
            conn.execute("UPDATE users SET role='owner' WHERE email='garrett-test@symoneural.com'")
        cust_tok, _ = api_module.auth_hook.register_customer("cust@example.com", "StrongPass!123")

        client = TestClient(api_module.app)

        # Public /api/context/profile redacts private emails, keeps hardware + skills + Sigils/Symojis
        pub = client.get("/api/context/profile")
        self.assertEqual(pub.status_code, 200)
        pub_doc = pub.json()
        self.assertEqual(pub_doc["identity"]["brand"], "SyMoNeuRaL")
        self.assertNotIn("email", pub_doc["identity"]["people"]["owner"])
        self.assertIn("system_admin", pub_doc["skills"]["domains"])

        # Owner receives full Ben + Garrett emails & concise_context
        c_owner = TestClient(api_module.app)
        c_owner.cookies.set("symon_session", owner_tok)
        adm_prof = c_owner.get("/api/context/profile")
        self.assertEqual(adm_prof.status_code, 200)
        self.assertEqual(adm_prof.json()["identity"]["people"]["owner"]["email"], "gmcdonald@symoneural.com")
        self.assertEqual(adm_prof.json()["identity"]["people"]["partner_reviewer"]["email"], "ben@symoneural.com")

        # Customer forbidden from toggling local transport
        c_cust = TestClient(api_module.app)
        c_cust.cookies.set("symon_session", cust_tok)
        self.assertEqual(c_cust.put("/api/admin/transport", json={"mode": "http"}).status_code, 403)

        # Owner can switch stdio <-> uds <-> http dynamically and invalid modes return 400
        self.assertEqual(c_owner.put("/api/admin/transport", json={"mode": "invalid"}).status_code, 400)
        r_uds = c_owner.put("/api/admin/transport", json={"mode": "uds"})
        self.assertEqual(r_uds.status_code, 200)
        self.assertEqual(r_uds.json()["local_transport"], "uds")
        r_http = c_owner.put("/api/admin/transport", json={"mode": "http"})
        self.assertEqual(r_http.status_code, 200)
        self.assertEqual(r_http.json()["local_transport"], "http")
        r_stdio = c_owner.put("/api/admin/transport", json={"mode": "stdio"})
        self.assertEqual(r_stdio.status_code, 200)
        self.assertEqual(r_stdio.json()["local_transport"], "stdio")

    def test_02_multimodal_chat_message_schema_and_connector_parsing(self) -> None:
        from engine.api.app import ChatMessage, _content_to_text
        from engine.api.hooks.connector_hook import ConnectorRegistry
        from engine.api.hooks.cpp_openweight import _normalize_reasoning

        self.assertEqual(_normalize_reasoning({"reasoning_enabled": False})[:2], (False, "none"))
        self.assertEqual(_normalize_reasoning({"reasoning_enabled": True, "reasoning_effort": "moderate"})[:2], (True, "low"))
        self.assertEqual(_normalize_reasoning({"reasoning_enabled": True, "reasoning_effort": "high"})[:2], (True, "medium"))
        self.assertEqual(_normalize_reasoning({"reasoning_enabled": True, "reasoning_effort": "ultra"})[:2], (True, "xhigh"))

        m = ChatMessage(
            role="user",
            content=[
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
                {"type": "text", "text": "What sticker is this?"},
            ],
        )
        self.assertEqual(_content_to_text(m.content), "What sticker is this?")

        reg = ConnectorRegistry()
        # Multimodal message asking about non-existent Gmail must still be caught honestly
        handled = reg.maybe_handle_chat_connector_request(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
                        {"type": "text", "text": "Check my Gmail inbox for receipts"},
                    ],
                }
            ],
            authenticated=True,
        )
        self.assertIsNotNone(handled)
        self.assertEqual(handled["handled_kind"], "external_account_unavailable")

    def test_03_all_compiled_sdks_execute_stdio_profile_cleanly(self) -> None:
        sdk_env = {
            **os.environ,
            "SYMON_STACK_ROOT": str(REPO_ROOT),
            "SYMON_PYTHON": sys.executable,
        }
        rs_bin = REPO_ROOT / "bridges/sdks/rs/target/release/symon-rs"
        if not rs_bin.is_file():
            subprocess.run(
                [
                    "cargo",
                    "build",
                    "--release",
                    "--offline",
                    "--manifest-path",
                    str(REPO_ROOT / "bridges/sdks/rs/Cargo.toml"),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )

        swift_bin = REPO_ROOT / "bridges/sdks/swift/bin/symon-swift"
        swift_tmp: tempfile.TemporaryDirectory[str] | None = None
        if not swift_bin.is_file():
            swift_tmp = tempfile.TemporaryDirectory(prefix="symon-swift-sdk-")
            self.addCleanup(swift_tmp.cleanup)
            swift_pkg = str(REPO_ROOT / "bridges/sdks/swift")
            subprocess.run(
                ["swift", "build", "-c", "release", "--package-path", swift_pkg, "--scratch-path", swift_tmp.name],
                check=True,
                capture_output=True,
                text=True,
                timeout=180,
            )
            bin_dir = subprocess.check_output(
                ["swift", "build", "-c", "release", "--package-path", swift_pkg, "--scratch-path", swift_tmp.name, "--show-bin-path"],
                text=True,
                timeout=30,
            ).strip()
            swift_bin = Path(bin_dir) / "symon-swift"

        # Primary consolidated first-party runtimes
        cmds = {
            "rust": [str(rs_bin), "--transport", "stdio", "--path", "/api/context/profile"],
            "swift": [str(swift_bin), "--transport", "stdio", "--path", "/api/context/profile"],
            "typescript": ["node", "--experimental-strip-types", str(REPO_ROOT / "bridges/sdks/ts/src/cli.ts"), "--transport", "stdio", "--path", "/api/context/profile"],
        }
        for name, cmd in cmds.items():
            proc = subprocess.run(cmd, env=sdk_env, capture_output=True, text=True, timeout=25)
            self.assertEqual(proc.returncode, 0, f"{name} failed: {proc.stderr}")
            doc = json.loads(proc.stdout.strip().splitlines()[-1])
            self.assertEqual(doc["runtime"], name)
            self.assertEqual(doc["transport"], "stdio")
            self.assertEqual(doc["status"], 200)
            self.assertEqual(doc["body"]["identity"]["brand"], "SyMoNeuRaL")

    def test_04_uds_hybrid_transport_and_zero_tcp_ports(self) -> None:
        import stat
        from bridges.sdks.python.symon_sdk import SymonPythonClient
        from engine.api.hooks.cpp_openweight import _use_stdio_inference
        from engine.api.hooks.transport_switch import get_local_transport, set_local_transport

        prev = get_local_transport()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sock_path = Path(tmp.name) / "symon-test.sock"
        set_local_transport("uds", updated_by="test_uds")
        self.addCleanup(lambda: set_local_transport(prev, updated_by="test_cleanup"))

        # Hybrid uds MUST keep native C++/CUDA inference on pure stdio
        old_cpp = os.environ.pop("CPP_BASE_URL", None)
        try:
            self.assertTrue(_use_stdio_inference())
        finally:
            if old_cpp is not None:
                os.environ["CPP_BASE_URL"] = old_cpp

        client = SymonPythonClient(transport="uds", uds_socket_path=sock_path)
        self.addCleanup(client.close)
        h = client.health()
        self.assertEqual(h["status"], "ok")
        prof = client.context_profile()
        self.assertEqual(prof["identity"]["brand"], "SyMoNeuRaL")
        tools = client.mcp_tools()
        self.assertGreaterEqual(len(tools), 1)
        self.assertEqual(stat.S_IMODE(sock_path.stat().st_mode), 0o600)

    def test_05_cpp_stdio_client_ddr4_mlock_and_cache_ram_flags(self) -> None:
        import resource
        from unittest import mock
        from engine.api.hooks.cpp_stdio_client import StdioEngineClient

        client = StdioEngineClient()
        model = Path("/tmp/fake-symon.gguf")
        keys = ("CPP_MLOCK", "CPP_CACHE_RAM_MB", "CPP_CTX_SIZE", "CPP_GPU_LAYERS", "SYMON_DISABLE_MMPROJ")
        saved = {k: os.environ.get(k) for k in keys}
        try:
            os.environ["SYMON_DISABLE_MMPROJ"] = "1"
            os.environ["CPP_CACHE_RAM_MB"] = "24576"
            os.environ["CPP_CTX_SIZE"] = "8192"
            os.environ["CPP_GPU_LAYERS"] = "999"

            os.environ["CPP_MLOCK"] = "1"
            argv_on = client._build_argv(model)
            self.assertIn("--cache-ram", argv_on)
            self.assertEqual(argv_on[argv_on.index("--cache-ram") + 1], "24576")
            self.assertIn("--load-mode", argv_on)
            self.assertEqual(argv_on[argv_on.index("--load-mode") + 1], "mmap+mlock")

            os.environ["CPP_MLOCK"] = "0"
            argv_off = client._build_argv(model)
            self.assertNotIn("--load-mode", argv_off)

            os.environ["CPP_MLOCK"] = "auto"
            with mock.patch("engine.api.hooks.cpp_stdio_client.resource.getrlimit", return_value=(resource.RLIM_INFINITY, resource.RLIM_INFINITY)):
                argv_auto_inf = client._build_argv(model)
                self.assertIn("--load-mode", argv_auto_inf)
            with mock.patch("engine.api.hooks.cpp_stdio_client.resource.getrlimit", return_value=(8 * 1024 * 1024, 8 * 1024 * 1024)):
                argv_auto_low = client._build_argv(model)
                self.assertNotIn("--load-mode", argv_auto_low)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main(verbosity=2)
