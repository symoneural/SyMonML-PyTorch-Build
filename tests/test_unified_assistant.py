"""Tests for SymonChat Unified Conversational Architecture (Step 2 & 3 verification).

Covers:
  1. Unified Open MCP & media tool routing across code, image, sticker cutout, SVG, and casual chat.
  2. Base64 stripping during Phase-1 tool selection without losing Vision image_url in Phase 2.
  3. Inline media execution (`generate_raster_image`, `cutout_attached_sticker`) inside `/v1/chat/completions`
     (stream=True & stream=False) with atomic reservation upgrade and zero duplicate billing.
  4. Insufficient credits guard (402) before GPU execution when balance covers initial chat hold (<=256)
     but is below the 500-token GPU render fee.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
API_DIR = REPO_ROOT / "engine" / "api"
for p in (str(REPO_ROOT),):
    if p not in sys.path:
        sys.path.insert(0, p)


class UnifiedAssistantRoutingAndBillingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp_path = Path(self._tmp.name)
        env_keys = (
            "SYMON_AUTOLOAD",
            "CUDA_VISIBLE_DEVICES",
            "SYMON_AUTH_DB_PATH",
            "SYMON_BILLING_DB_PATH",
            "SYMON_REQUIRE_AUTH",
            "SYMON_CHAT_DEFAULT_BACKEND",
            "SYMON_CPP_CHAT_API",
            "SYMON_SIGIL_RENDERS_DIR",
        )
        old_env = {k: os.environ.get(k) for k in env_keys}

        def _restore_env() -> None:
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        self.addCleanup(_restore_env)

        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
        os.environ["SYMON_AUTH_DB_PATH"] = str(tmp_path / "auth.sqlite3")
        os.environ["SYMON_BILLING_DB_PATH"] = str(tmp_path / "billing.sqlite3")
        os.environ["SYMON_REQUIRE_AUTH"] = "1"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
        os.environ["SYMON_CPP_CHAT_API"] = "chat"
        renders_dir = tmp_path / "renders"
        renders_dir.mkdir(parents=True, exist_ok=True)
        os.environ["SYMON_SIGIL_RENDERS_DIR"] = str(renders_dir)

        import engine.api.hooks.auth_hook as auth_hook
        import engine.api.hooks.billing_hook as billing_hook
        import engine.api.hooks.open_mcp_gateway as omg
        from engine.api import app as api_app
        from engine.app.sigils import render as sigil_render

        self.auth_hook = auth_hook.AuthAccessHook(tmp_path / "auth.sqlite3")
        self.billing_hook = billing_hook.BillingLedgerHook(tmp_path / "billing.sqlite3")
        self.gw = omg.OpenMcpGateway(cache_db_path=tmp_path / "mcp_cache.sqlite3")

        orig_auth = api_app.auth_hook
        orig_billing = api_app.billing_hook
        orig_gw = omg._DEFAULT_GATEWAY
        orig_renders = sigil_render.RENDERS
        orig_backend = api_app.CHAT_DEFAULT_BACKEND

        api_app.auth_hook = self.auth_hook
        api_app.billing_hook = self.billing_hook
        omg._DEFAULT_GATEWAY = self.gw
        sigil_render.RENDERS = renders_dir
        api_app.CHAT_DEFAULT_BACKEND = "cpp"

        def _restore_globals() -> None:
            api_app.auth_hook = orig_auth
            api_app.billing_hook = orig_billing
            omg._DEFAULT_GATEWAY = orig_gw
            sigil_render.RENDERS = orig_renders
            api_app.CHAT_DEFAULT_BACKEND = orig_backend

        self.addCleanup(_restore_globals)
        self.api_app = api_app

    def tearDown(self) -> None:
        return None

    def test_unified_tool_selection_crosses_categories_and_strips_b64_in_phase1(self) -> None:
        from engine.api.hooks.open_mcp_gateway import OpenMcpGateway
        from engine.api.hooks.open_mcp_orchestrator import _strip_b64_for_tool_select, select_candidate_tools

        gw = OpenMcpGateway(cache_db_path=Path(self._tmp.name) / "gw.sqlite3")

        # 1. Code/package query in unified "chat" category now exposes PyPI/code tools!
        code_cands = select_candidate_tools(
            gw, "Check the latest pypi version of fastapi", category="chat"
        )
        names = {(c["server_id"], c["tool_name"]) for c in code_cands}
        self.assertIn(("symon_public_intel", "package_registry_lookup"), names)

        # 2. Vector SVG sticker request skips media diffusion & external lookup -> direct Symon 27B SVG!
        svg_cands = select_candidate_tools(
            gw, "Make a minimalist geometric raven SVG badge sticker", category="chat"
        )
        self.assertEqual(svg_cands, [])

        # 3. Raster image creation exposes generate_raster_image cleanly
        img_cands = select_candidate_tools(
            gw, "Generate a photorealistic image of a red fox in snowy pine woods", category="chat"
        )
        self.assertTrue(any(c["tool_name"] == "generate_raster_image" for c in img_cands))

        # 4. Attached image + sticker cutout exposes cutout_attached_sticker, while vision question exposes 0
        cut_cands = select_candidate_tools(
            gw, "Remove background and make this photo a transparent sticker", category="chat", has_attached_image=True
        )
        self.assertEqual([c["tool_name"] for c in cut_cands], ["cutout_attached_sticker"])

        vis_cands = select_candidate_tools(
            gw, "What model GPU is inside this photo?", category="chat", has_attached_image=True
        )
        self.assertEqual(vis_cands, [])

        # 5. Phase-1 base64 stripping preserves text without leaking huge base64 strings into tool selection
        stripped = _strip_b64_for_tool_select([
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * 5000}},
                    {"type": "text", "text": "Cut out a sticker from this"},
                ],
            }
        ])
        self.assertIn("[Attached user image present", stripped[0]["content"])
        self.assertNotIn("A" * 50, stripped[0]["content"])

    def test_unified_chat_inline_cutout_and_raster_image_streaming_and_402_guard(self) -> None:
        from engine.app.sigils import png as sigil_png
        from engine.app.sigils import render as sigil_render

        token, user = self.auth_hook.register_customer("unified-qa@example.test", "UnifiedPass!123")
        uid = int(user["id"])
        self.billing_hook.credit_tokens(
            user_id=uid,
            email=user["email"],
            tokens=600,
            kind="admin_grant",
            note="test_grant",
        )

        # Tiny valid 16x16 RGBA PNG (magenta matte border + emerald center subject) for CPU sticker cutout test
        w = h = 16
        r_p = bytearray(w * h)
        g_p = bytearray(w * h)
        b_p = bytearray(w * h)
        a_p = bytearray([255] * (w * h))
        for y in range(h):
            for x in range(w):
                idx = y * w + x
                if 4 <= x < 12 and 4 <= y < 12:
                    r_p[idx], g_p[idx], b_p[idx] = 0, 224, 144
                else:
                    r_p[idx], g_p[idx], b_p[idx] = 255, 0, 255
        raw_png = sigil_png.write_rgba(w, h, [bytes(r_p), bytes(g_p), bytes(b_p), bytes(a_p)])
        b64_uri = "data:image/png;base64," + base64.b64encode(raw_png).decode("ascii")

        def fake_cutout_llm(payload: dict) -> dict:
            return {
                "id": "p1-cut",
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": '<tool_call>{"name":"symon_creative_studio::cutout_attached_sticker","arguments":{}}</tool_call>',
                    },
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 20, "completion_tokens": 12, "total_tokens": 32},
            }

        def fake_image_llm(payload: dict) -> dict:
            return {
                "id": "p1-img",
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": '<tool_call>{"name":"symon_creative_studio::generate_raster_image","arguments":{"prompt":"neon cyberpunk owl","size":768}}</tool_call>',
                    },
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 22, "completion_tokens": 15, "total_tokens": 37},
            }

        async def fake_sigil_run(argv, timeout=900, acquire_timeout=300):
            out_idx = argv.index("-o") + 1
            Path(argv[out_idx]).write_bytes(raw_png)
            return 0, b"", 0.01, 0.25

        client = TestClient(self.api_app.app)
        client.cookies.set(self.api_app.SESSION_COOKIE_NAME, token)

        with (
            patch.object(self.api_app, "_customer_chat_enabled", return_value=True),
            patch.object(self.api_app, "_enforce_model_activation", return_value={"id": "symon-27b"}),
            patch.object(self.api_app, "should_use_openweight_chat", return_value=True),
            patch.object(sigil_render, "weights_present", return_value=True),
            patch.object(sigil_render, "run", side_effect=fake_sigil_run),
        ):
            # 1. CPU sticker cutout via unified /v1/chat/completions stream (charges exactly 25 tokens -> 575 left!)
            with patch.object(self.api_app, "cpp_chat_completion", side_effect=fake_cutout_llm):
                r_cut = client.post(
                    "/v1/chat/completions",
                    json={
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "image_url", "image_url": {"url": b64_uri}},
                                    {"type": "text", "text": "Turn this into a sticker cutout"},
                                ],
                            }
                        ],
                        "stream": True,
                    },
                )
            self.assertEqual(r_cut.status_code, 200)
            events = [
                json.loads(line[5:].strip())
                for line in r_cut.text.splitlines()
                if line.startswith("data:") and line[5:].strip() not in ("", "[DONE]")
            ]
            media_ev = [e for e in events if e.get("stickers")]
            self.assertEqual(len(media_ev), 1)
            self.assertEqual(media_ev[0]["stickers"][0]["kind"], "sticker")
            self.assertEqual(media_ev[0]["usage"]["billed_tokens"], 25)
            self.assertEqual(media_ev[0]["usage"]["remaining_tokens"], 575)

            # 2. GPU raster image via unified /v1/chat/completions (charges exactly 500 tokens -> 75 left!)
            with patch.object(self.api_app, "cpp_chat_completion", side_effect=fake_image_llm):
                r_img = client.post(
                    "/v1/chat/completions",
                    json={
                        "messages": [{"role": "user", "content": "Generate a photorealistic image of a neon owl"}],
                        "stream": False,
                    },
                )
            self.assertEqual(r_img.status_code, 200)
            img_body = r_img.json()
            self.assertEqual(img_body["stickers"][0]["kind"], "image")
            self.assertEqual(img_body["usage"]["billed_tokens"], 500)
            self.assertEqual(img_body["usage"]["remaining_tokens"], 75)

            # 3. Insufficient credits (75 left < 500 needed) releases hold and refuses 402 cleanly without charging!
            with patch.object(self.api_app, "cpp_chat_completion", side_effect=fake_image_llm):
                r_402 = client.post(
                    "/v1/chat/completions",
                    json={
                        "messages": [{"role": "user", "content": "Generate another image please"}],
                        "stream": False,
                    },
                )
            self.assertEqual(r_402.status_code, 402)
            bal_after = self.billing_hook.get_balance(uid)
            self.assertEqual(bal_after, 75)


if __name__ == "__main__":
    unittest.main(verbosity=2)
