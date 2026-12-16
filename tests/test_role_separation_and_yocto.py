#!/usr/bin/env python3
"""Verify Symon three-role separation (ThinClient, Server, Engine), FHS paths, and Yocto layers."""
from __future__ import annotations

import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks import cpp_hook  # noqa: E402
from portal import flask_app  # noqa: E402
from shared import runtime_paths  # noqa: E402


class RuntimePathsTests(unittest.TestCase):
    def test_env_overrides_resolve_cleanly_without_home_hardcodes(self) -> None:
        src = (REPO_ROOT / "shared" / "runtime_paths.py").read_text(encoding="utf-8")
        self.assertNotIn("/home/google", src)

        with tempfile.TemporaryDirectory() as td:
            models = Path(td) / "models"
            render_bin = Path(td) / "symon-render"
            with mock.patch.dict(
                os.environ,
                {
                    "SYMON_ROLE": "engine",
                    "SYMON_MODELS_DIR": str(models),
                    "SYMON_RENDER_BIN": str(render_bin),
                },
                clear=False,
            ):
                self.assertEqual(runtime_paths.runtime_role(), "engine")
                self.assertEqual(runtime_paths.models_dir(), models)
                self.assertEqual(runtime_paths.default_llm_model(), models / "Symon-27B-IQ4_XS.gguf")
                self.assertEqual(runtime_paths.default_mmproj_model(), models / "mmproj-BF16.gguf")
                self.assertEqual(runtime_paths.default_sd_checkpoint(), models / "sd" / "SSD-1B-A1111.safetensors")
                self.assertEqual(runtime_paths.default_render_binary(), render_bin)

    def test_fhs_models_dir_preferred_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_fhs = Path(td) / "fhs-models"
            fake_fhs.mkdir()
            with (
                mock.patch.object(runtime_paths, "FHS_MODELS_DIR", fake_fhs),
                mock.patch.dict(os.environ, {"SYMON_MODELS_DIR": ""}, clear=False),
            ):
                self.assertEqual(runtime_paths.models_dir(), fake_fhs)


class StatelessThinClientTests(unittest.TestCase):
    def test_thinclient_proxies_to_separate_server_without_spawning_local_workers(self) -> None:
        seen: list[tuple[str, str, str]] = []

        class _ServerHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                seen.append((self.command, self.path, self.headers.get("Cookie", "")))
                if self.path == "/health":
                    body = json.dumps({"status": "ok", "role": "server"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == "/api/stream-test":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(b"data: hello-from-server\n\n")
                    self.wfile.flush()
                    return
                self.send_response(404)
                self.end_headers()

            def log_message(self, fmt: str, *args: object) -> None:  # noqa: A002
                return

        httpd = socketserver.TCPServer(("127.0.0.1", 0), _ServerHandler)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        self.addCleanup(httpd.shutdown)
        self.addCleanup(httpd.server_close)

        client = flask_app.app.test_client()
        with (
            mock.patch.dict(os.environ, {"SYMON_ROLE": "thinclient"}, clear=False),
            mock.patch.object(flask_app, "API_UPSTREAM", f"http://127.0.0.1:{port}"),
            mock.patch.object(flask_app, "API_UPSTREAM_EXPLICIT", False),
            mock.patch.object(
                flask_app,
                "get_api_stdio_bridge",
                side_effect=AssertionError("Symon_ThinClient must never spawn local stdio API"),
            ),
            mock.patch.object(
                flask_app,
                "get_api_uds_bridge",
                side_effect=AssertionError("Symon_ThinClient must never spawn local UDS API"),
            ),
            mock.patch.object(
                flask_app,
                "get_http_supervisor",
                side_effect=AssertionError("Symon_ThinClient must never supervise local HTTP backends"),
            ),
        ):
            self.assertFalse(flask_app._use_api_stdio())
            self.assertFalse(flask_app._use_api_uds())
            self.assertFalse(flask_app._use_mcp_stdio())

            client.set_cookie("symon_session", "test-tok")
            r_health = client.get("/health")
            self.assertEqual(r_health.status_code, 200)
            self.assertEqual(r_health.get_json(), {"status": "ok", "role": "server"})

            r_sse = client.get("/api/stream-test")
            self.assertEqual(r_sse.status_code, 200)
            self.assertIn(b"hello-from-server", r_sse.data)
            self.assertEqual(r_sse.headers.get("X-Accel-Buffering"), "no")

        self.assertEqual(seen[0], ("GET", "/health", "symon_session=test-tok"))
        self.assertEqual(seen[1][0:2], ("GET", "/api/stream-test"))

    def test_server_to_engine_http_switch_disables_local_stdio(self) -> None:
        with mock.patch.dict(os.environ, {"CPP_BASE_URL": "http://10.5.5.3:9200"}, clear=False):
            self.assertFalse(cpp_hook._use_stdio_inference())
            self.assertEqual(cpp_hook._default_cpp_url(), "http://10.5.5.3:9200")


class YoctoThreeLayerStackTests(unittest.TestCase):
    def test_reference_manual_layers_images_and_fhs_hygiene(self) -> None:
        os_root = REPO_ROOT / "firmware" / "symon-os"
        for rel in (
            "README.md",
            "meta-symon-bsp/conf/layer.conf",
            "meta-symon-bsp/conf/machine/symon-x86-64.conf",
            "meta-symon-bsp/conf/machine/symon-rtx5070ti.conf",
            "meta-symon-bsp/recipes-devtools/cuda-redist/cuda-runtime-redist_13.4.3.bb",
            "meta-symon-bsp/recipes-graphics/nvidia-driver/nvidia-driver_615.71.10.bb",
            "meta-symon-bsp/recipes-kernel/linux/linux-yocto_%.bbappend",
            "meta-symon-distro/conf/layer.conf",
            "meta-symon-distro/conf/distro/symon.conf",
            "meta-symon-distro/conf/templates/symon-os/bblayers.conf.sample",
            "meta-symon-distro/conf/templates/symon-os/local.conf.sample",
            "meta-symon-distro/conf/templates/symon-os/conf-notes.txt",
            "meta-symon/conf/layer.conf",
            "meta-symon/recipes-devtools/python/python3-starlette_0.41.3.bb",
            "meta-symon/recipes-devtools/python/python3-fastapi_0.115.6.bb",
            "meta-symon/recipes-devtools/python/python3-uvicorn_0.32.1.bb",
            "meta-symon/recipes-core/packagegroups/packagegroup-symon-thinclient.bb",
            "meta-symon/recipes-core/packagegroups/packagegroup-symon-server.bb",
            "meta-symon/recipes-core/packagegroups/packagegroup-symon-engine.bb",
            "meta-symon/recipes-core/images/symon-image-thinclient.bb",
            "meta-symon/recipes-core/images/symon-image-server.bb",
            "meta-symon/recipes-core/images/symon-image-engine.bb",
            "meta-symon/recipes-symon/symon-thinclient/symon-thinclient_1.0.0.bb",
            "meta-symon/recipes-symon/symon-server/symon-server_1.0.0.bb",
            "meta-symon/recipes-symon/symon-engine/symon-engine-llamacpp_1.0.0.bb",
            "meta-symon/recipes-symon/symon-engine/symon-engine-cuda_0.1.0.bb",
        ):
            self.assertTrue((os_root / rel).is_file(), f"Missing Yocto file: {rel}")

        # Zero /home/google hardcodes in any Yocto layer file (README example excluded).
        for p in os_root.rglob("*"):
            if p.is_file() and p.name != "README.md":
                txt = p.read_text(encoding="utf-8")
                self.assertNotIn("/home/google", txt, f"Hardcoded home path leaked into {p}")

        # Verify CUDA 13.4.3 redistributable recipe has real 64-hex SHA-256 checksums.
        cuda_bb = (
            os_root / "meta-symon-bsp/recipes-devtools/cuda-redist/cuda-runtime-redist_13.4.3.bb"
        ).read_text(encoding="utf-8")
        sha_matches = re.findall(r'SRC_URI\[(?:cudart|cublas)\.sha256sum\]\s*=\s*"([0-9a-f]{64})"', cuda_bb)
        self.assertEqual(len(sha_matches), 2, "Expected verified 64-hex SHA-256 sums for cudart and cublas")

        # Verify both Symon_Engine recipes provide virtual/symon-engine without triggering QA [virtual-slash].
        for eng in ("symon-engine-llamacpp_1.0.0.bb", "symon-engine-cuda_0.1.0.bb"):
            txt = (os_root / "meta-symon/recipes-symon/symon-engine" / eng).read_text(encoding="utf-8")
            self.assertIn('PROVIDES = "virtual/symon-engine"', txt)
            self.assertNotIn("RPROVIDES:${PN} = \"virtual/", txt)
        eng_pg = (os_root / "meta-symon/recipes-core/packagegroups/packagegroup-symon-engine.bb").read_text(encoding="utf-8")
        self.assertIn("${VIRTUAL-RUNTIME_symon-engine}", eng_pg)
        self.assertNotRegex(eng_pg, r'RDEPENDS:[^"]*virtual/')

        # Verify NVIDIA 615.71.10 driver recipe uses live tesla URL and pinned 64-hex SHA-256.
        drv_bb = (os_root / "meta-symon-bsp/recipes-graphics/nvidia-driver/nvidia-driver_615.71.10.bb").read_text(encoding="utf-8")
        self.assertIn("us.download.nvidia.com/tesla/${PV}/NVIDIA-Linux-x86_64-${PV}.run", drv_bb)
        self.assertRegex(drv_bb, r'NVIDIA_DRIVER_SHA256\s*\?=\s*"[0-9a-f]{64}"')

        # Verify pure-Python ASGI recipes pin SHA-256 and LICENSE MD5.
        for py_bb in ("python3-starlette_0.41.3.bb", "python3-fastapi_0.115.6.bb", "python3-uvicorn_0.32.1.bb"):
            ptxt = (os_root / "meta-symon/recipes-devtools/python" / py_bb).read_text(encoding="utf-8")
            self.assertRegex(ptxt, r'SRC_URI\[sha256sum\]\s*=\s*"[0-9a-f]{64}"', py_bb)
            self.assertRegex(ptxt, r'md5=[0-9a-f]{32}', py_bb)

        # Verify Symon_Server image has SYMON_COLOCATE_ENGINE toggle for single-box vs rack split.
        srv_img = (os_root / "meta-symon/recipes-core/images/symon-image-server.bb").read_text(encoding="utf-8")
        self.assertIn("SYMON_COLOCATE_ENGINE", srv_img)

        # Verify host role launcher & systemd unit templates parse cleanly.
        run_role = REPO_ROOT / "scripts" / "run_role.sh"
        self.assertTrue(run_role.is_file())
        chk = subprocess.run(["bash", "-n", str(run_role)], capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0, chk.stderr)
        for unit in ("symon-thinclient.service", "symon-server.service", "symon-engine.service"):
            self.assertTrue((REPO_ROOT / "systemd" / unit).is_file(), f"Missing systemd/{unit}")

        # Verify project-local NVIDIA CUDA docs MCP plugin JSON.
        plugin_dir = REPO_ROOT / ".agents" / "plugins" / "nvidia-cuda-docs"
        pjson = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
        mjson = json.loads((plugin_dir / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertEqual(pjson["name"], "nvidia-cuda-docs")
        self.assertEqual(
            mjson["mcpServers"]["nvidia-cuda-docs"]["url"],
            "https://api.copilot.nsight.ngc.nvidia.com/mcp/cuda-docs",
        )

    def test_symon_cuda_engine_and_yocto_wiring(self) -> None:
        cuda_root = REPO_ROOT / "engine" / "cuda"
        expected_sources = (
            "CMakeLists.txt",
            "README.md",
            "include/symon_cuda/format.hpp",
            "include/symon_cuda/vram_arena.hpp",
            "include/symon_cuda/kernels.hpp",
            "include/symon_cuda/kv_cache.hpp",
            "include/symon_cuda/nvtx_scope.hpp",
            "src/format_io.cpp",
            "src/vram_arena.cu",
            "src/codec_kernels.cu",
            "src/core_kernels.cu",
            "src/kv_cache.cu",
            "src/symon_cuda_host_test.cpp",
            "src/symon_cuda_bench.cu",
        )
        for rel in expected_sources:
            path = cuda_root / rel
            self.assertTrue(path.is_file(), f"Missing engine/cuda source file: {rel}")
            self.assertNotIn("/home/google", path.read_text(encoding="utf-8"), f"Hardcoded path in {rel}")

        eng_dir = REPO_ROOT / "firmware/symon-os/meta-symon/recipes-symon/symon-engine"
        cuda_bb = (eng_dir / "symon-engine-cuda_0.1.0.bb").read_text(encoding="utf-8")
        self.assertIn("${SYMONSTACK_ROOT}/engine/cuda", cuda_bb)
        self.assertIn('SYMON_CUDA_ARCH ?= "120a"', cuda_bb)
        self.assertIn('DEPENDS = "cuda-runtime-redist"', cuda_bb)
        self.assertIn("file://run-ptest", cuda_bb)
        self.assertIn("${libdir}/libsymon_cuda.so.*", cuda_bb)

        run_ptest = eng_dir / "files" / "run-ptest"
        self.assertTrue(run_ptest.is_file())
        chk = subprocess.run(["sh", "-n", str(run_ptest)], capture_output=True, text=True)
        self.assertEqual(chk.returncode, 0, chk.stderr)

        redist_bb = (
            REPO_ROOT / "firmware/symon-os/meta-symon-bsp/recipes-devtools/cuda-redist/cuda-runtime-redist_13.4.3.bb"
        ).read_text(encoding="utf-8")
        self.assertIn("CUDA_UNPACK_ROOT", redist_bb)

        # If libsymon_cuda.so is built locally, confirm its NVIDIA SONAMEs stay strictly inside cuda-runtime-redist.
        built_so = cuda_root / "build" / "libsymon_cuda.so"
        if built_so.is_file():
            rd = subprocess.run(["readelf", "-d", str(built_so)], capture_output=True, text=True, check=True)
            needed = re.findall(r"\(NEEDED\)\s+Shared library:\s+\[([^\]]+)\]", rd.stdout)
            allowed_nvidia = {"libcudart.so.13", "libcublas.so.13", "libcublasLt.so.13"}
            nvidia_deps = {lib for lib in needed if lib.startswith(("libcu", "libnv"))}
            self.assertTrue(nvidia_deps, "libsymon_cuda.so must link CUDA runtime")
            self.assertLessEqual(
                nvidia_deps,
                allowed_nvidia,
                f"Unexpected NVIDIA shared libs outside cuda-runtime-redist: {nvidia_deps - allowed_nvidia}",
            )


if __name__ == "__main__":
    unittest.main()
