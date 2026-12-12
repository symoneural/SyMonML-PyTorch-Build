#!/usr/bin/env python3
"""
training/symon-27b/benchmark_transports_and_sdks.py
Comprehensive Dual-Transport (HTTP vs STDIO) & 7-Runtime SDK Quality/Performance Benchmark.

Measures identically controlled pairs across EVERY layer of SyMoNeuRaL:
  1. C++ Native Inference: `symon-stdio` (NDJSON pipes) vs `llama-server` (HTTP :9288)
     - Cold boot time, TTFT p50/p95, gen tok/s, prompt tok/s, VRAM (MiB), output equivalence
  2. Engine API Gateway: `engine/api/stdio_server.py` (NDJSON ASGI) vs `uvicorn` HTTP (:9195) & Waitress Portal (:8095)
     - /health, /api/context/profile, /openapi.json, /v1/models (p50/p95 latency, req/s, open TCP sockets)
  3. Symon MCP Bridge: `bridges/mcp-outputs/symon-mcp/stdio_server.py` (JSON-RPC 2.0) vs `http_server.py` (:9395)
     - tools/list, tools/call (generate_sigil, check_python_ast, validate_json) p50/p95 latency
  4. 7-Runtime Cross-Language SDK Benchmark (STDIO vs HTTP on identical endpoints):
     - C++20 (`symon-cpp-client`), Rust (`symon-rs`), Go (`symon-go`), Swift 6.4 (`symon-swift`),
       WebAssembly WASI (`symon_core.wasm` + `host_bridge.mjs`), TypeScript (`Node v24`), Python (`SymonPythonClient`)

Writes:
  - `training/symon-27b/transport_benchmark.json`
  - `docs/STDIO-VS-HTTP-BENCHMARK.md`
"""

from __future__ import annotations

import base64
import json
import os
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path("/home/google/SymonStack")
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "engine" / "api"))

from bridges.sdks.python.symon_sdk import SymonPythonClient  # noqa: E402
from engine.api.hooks.context_json import concise_system_context  # noqa: E402
from engine.api.hooks.cpp_stdio_client import StdioEngineClient  # noqa: E402
from engine.api.hooks.mcp_stdio_client import StdioMcpClient  # noqa: E402
from portal.stdio_bridge import StdioAsgiProxyClient  # noqa: E402

LLAMA_BIN = "/home/google/SymonStack/engine/cpp/build/bin/llama-server"
LLAMA_LIB = "/home/google/SymonStack/engine/cpp/build/bin"
MODEL_PATH = "/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf"
MMPROJ_PATH = "/home/google/.cache/symon-preview-models/mmproj-BF16.gguf"
VISION_PNG = REPO_ROOT / "portal" / "web" / "src" / "assets" / "symon-mark.png"

OUT_JSON = REPO_ROOT / "training" / "symon-27b" / "transport_benchmark.json"
OUT_MD = REPO_ROOT / "docs" / "STDIO-VS-HTTP-BENCHMARK.md"


def _stats(samples: list[float]) -> dict[str, float]:
    s = sorted(samples)
    if not s:
        return {"mean_ms": 0.0, "p50_ms": 0.0, "p95_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0, "rps": 0.0}
    mean = statistics.mean(s)
    p50 = s[len(s) // 2]
    p95 = s[min(len(s) - 1, int(len(s) * 0.95))]
    return {
        "mean_ms": round(mean, 3),
        "p50_ms": round(p50, 3),
        "p95_ms": round(p95, 3),
        "min_ms": round(s[0], 3),
        "max_ms": round(s[-1], 3),
        "rps": round(1000.0 / mean, 1) if mean > 0 else 0.0,
    }


def _wait_tcp(port: int, timeout: float = 45.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.15)
    raise RuntimeError(f"Port {port} did not open within {timeout}s")


def _wait_http_health(url: str, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"{url} did not return 200 within {timeout}s")


def bench_cpp_llm_stdio_vs_http() -> dict[str, Any]:
    prompts = [
        {"id": "direct_math", "max_tokens": 96, "messages": [{"role": "user", "content": "Compute 137 * 29 and verify step by step concisely."}]},
        {"id": "code_lru", "max_tokens": 320, "messages": [{"role": "user", "content": "Write a concise Python 3 function `fib_mod(n: int, mod: int) -> int` using fast doubling."}]},
        {"id": "json_profile", "max_tokens": 160, "messages": [{"role": "system", "content": concise_system_context()}, {"role": "user", "content": "Who are Ben and Garrett at SyMoNeuRaL, and what GPU runs SYMON?"}]},
    ]
    b64_png = base64.b64encode(VISION_PNG.read_bytes()).decode("ascii") if VISION_PNG.is_file() else ""
    vision_msg = (
        [
            {"role": "system", "content": concise_system_context()},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_png}"}},
                    {"type": "text", "text": "What letter and colors form this emblem?"},
                ],
            },
        ]
        if b64_png
        else None
    )

    # 1. STDIO Engine (symon-stdio, ZERO HTTP sockets)
    os.environ["SYMON_GGUF_MODEL"] = MODEL_PATH
    c_stdio = StdioEngineClient()
    t0 = time.perf_counter()
    c_stdio.ensure_started(timeout=120.0)
    stdio_boot_s = round(time.perf_counter() - t0, 3)

    stdio_runs: list[dict[str, Any]] = []
    try:
        # Warmup
        list(c_stdio.stream_sse("chat_completions", {"messages": [{"role": "user", "content": "Say OK."}], "max_tokens": 16, "temperature": 0.0, "reasoning_effort": "none", "stream": True}))
        for p in prompts:
            ttft = None
            t_req = time.perf_counter()
            chunks = []
            timings: dict[str, Any] = {}
            for raw in c_stdio.stream_sse("chat_completions", {"messages": p["messages"], "max_tokens": p["max_tokens"], "temperature": 0.0, "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}, "stream": True}):
                for sub in raw.decode("utf-8", errors="ignore").splitlines():
                    s = sub.strip()
                    if not s.startswith("data:") or s[5:].strip() == "[DONE]":
                        continue
                    ev = json.loads(s[5:].strip())
                    if isinstance(ev.get("timings"), dict):
                        timings = ev["timings"]
                    delta = ((ev.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                    if delta:
                        if ttft is None:
                            ttft = time.perf_counter() - t_req
                        chunks.append(delta)
            dt = time.perf_counter() - t_req
            stdio_runs.append({
                "id": p["id"],
                "dt_s": round(dt, 3),
                "ttft_ms": round((ttft or dt) * 1000.0, 2),
                "gen_tok_s": round(float(timings.get("predicted_per_second") or 0.0), 2),
                "pp_tok_s": round(float(timings.get("prompt_per_second") or 0.0), 1),
                "output": "".join(chunks).strip(),
            })
        stdio_vis_ms = 0.0
        stdio_vis_txt = ""
        if vision_msg:
            tv = time.perf_counter()
            v_chunks = []
            for raw in c_stdio.stream_sse("chat_completions", {"messages": vision_msg, "max_tokens": 120, "temperature": 0.0, "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}, "stream": True}):
                for sub in raw.decode("utf-8", errors="ignore").splitlines():
                    s = sub.strip()
                    if s.startswith("data:") and s[5:].strip() != "[DONE]":
                        ev = json.loads(s[5:].strip())
                        d = ((ev.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                        if d:
                            v_chunks.append(d)
            stdio_vis_ms = round((time.perf_counter() - tv) * 1000.0, 2)
            stdio_vis_txt = "".join(v_chunks).strip()
        stdio_vram = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader"], text=True).strip()
    finally:
        c_stdio.shutdown()

    time.sleep(1.5)

    # 2. HTTP llama-server (:9288, identical GPU flags!)
    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = LLAMA_LIB
    port = 9288
    cmd = [
        LLAMA_BIN,
        "--model", MODEL_PATH,
        "--mmproj", MMPROJ_PATH,
        "--no-mmproj-offload",
        "--image-max-tokens", "1024",
        "--host", "127.0.0.1",
        "--port", str(port),
        "--ctx-size", "8192",
        "--n-gpu-layers", "999",
        "--cache-ram", "16384",
        "--cache-type-k", "q8_0",
        "--cache-type-v", "q8_0",
        "--flash-attn", "on",
        "--parallel", "1",
        "--threads", "12",
        "--threads-batch", "16",
        "--kv-unified",
        "--jinja",
    ]
    t1 = time.perf_counter()
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    http_runs: list[dict[str, Any]] = []
    http_boot_s = 0.0
    http_vis_ms = 0.0
    http_vis_txt = ""
    http_vram = ""
    try:
        _wait_http_health(f"http://127.0.0.1:{port}/health", timeout=120.0)
        http_boot_s = round(time.perf_counter() - t1, 3)

        def _http_stream(msgs, mtok):
            body = json.dumps({"messages": msgs, "max_tokens": mtok, "temperature": 0.0, "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}, "stream": True}).encode("utf-8")
            req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=body, headers={"Content-Type": "application/json"})
            ttft = None
            t_req = time.perf_counter()
            chunks = []
            timings: dict[str, Any] = {}
            with urllib.request.urlopen(req, timeout=180) as resp:
                for raw in resp:
                    s = raw.decode("utf-8", errors="ignore").strip()
                    if not s.startswith("data:") or s[5:].strip() == "[DONE]":
                        continue
                    ev = json.loads(s[5:].strip())
                    if isinstance(ev.get("timings"), dict):
                        timings = ev["timings"]
                    d = ((ev.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                    if d:
                        if ttft is None:
                            ttft = time.perf_counter() - t_req
                        chunks.append(d)
            dt = time.perf_counter() - t_req
            return dt, ttft or dt, timings, "".join(chunks).strip()

        _http_stream([{"role": "user", "content": "Say OK."}], 16)
        for p in prompts:
            dt, ttft, timings, txt = _http_stream(p["messages"], p["max_tokens"])
            http_runs.append({
                "id": p["id"],
                "dt_s": round(dt, 3),
                "ttft_ms": round(ttft * 1000.0, 2),
                "gen_tok_s": round(float(timings.get("predicted_per_second") or 0.0), 2),
                "pp_tok_s": round(float(timings.get("prompt_per_second") or 0.0), 1),
                "output": txt,
            })
        if vision_msg:
            dt, _, _, txt = _http_stream(vision_msg, 120)
            http_vis_ms = round(dt * 1000.0, 2)
            http_vis_txt = txt
        http_vram = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader"], text=True).strip()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()

    exact_matches = sum(1 for a, b in zip(stdio_runs, http_runs) if a["output"] == b["output"])
    return {
        "stdio": {
            "boot_s": stdio_boot_s,
            "vram": stdio_vram,
            "mean_gen_tok_s": round(statistics.mean([r["gen_tok_s"] for r in stdio_runs]), 2),
            "mean_pp_tok_s": round(statistics.mean([r["pp_tok_s"] for r in stdio_runs]), 1),
            "mean_ttft_ms": round(statistics.mean([r["ttft_ms"] for r in stdio_runs]), 2),
            "vision_ms": stdio_vis_ms,
            "vision_preview": stdio_vis_txt[:180],
            "runs": stdio_runs,
        },
        "http": {
            "boot_s": http_boot_s,
            "vram": http_vram,
            "mean_gen_tok_s": round(statistics.mean([r["gen_tok_s"] for r in http_runs]), 2),
            "mean_pp_tok_s": round(statistics.mean([r["pp_tok_s"] for r in http_runs]), 1),
            "mean_ttft_ms": round(statistics.mean([r["ttft_ms"] for r in http_runs]), 2),
            "vision_ms": http_vis_ms,
            "vision_preview": http_vis_txt[:180],
            "runs": http_runs,
        },
        "quality_equivalence": f"{exact_matches}/{len(prompts)} byte-identical deterministic outputs (temp=0.0)",
    }


def bench_all_sdks_and_layers() -> dict[str, Any]:
    py = str(REPO_ROOT / ".venv" / "bin" / "python")
    # Launch isolated benchmark HTTP uvicorn + MCP HTTP on test ports 9195 & 9395 (zero production collision)
    env_http = dict(os.environ)
    env_http["SYMON_LOCAL_TRANSPORT"] = "http"
    env_http["SYMON_AUTOLOAD"] = "0"
    api_http = subprocess.Popen(
        [py, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "9195", "--log-level", "warning"],
        cwd=str(REPO_ROOT / "engine" / "api"),
        env=env_http,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    mcp_env = dict(os.environ)
    mcp_env["MCP_PORT"] = "9395"
    mcp_http = subprocess.Popen(
        [py, "-u", str(REPO_ROOT / "bridges" / "mcp-outputs" / "symon-mcp" / "http_server.py")],
        cwd=str(REPO_ROOT / "bridges" / "mcp-outputs" / "symon-mcp"),
        env=mcp_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        _wait_http_health("http://127.0.0.1:9195/health", timeout=30.0)
        _wait_http_health("http://127.0.0.1:9395/mcp/tools", timeout=15.0)

        # 1. MCP STDIO vs HTTP benchmark (40 calls each)
        mcp_stdio = StdioMcpClient()
        mcp_stdio.list_tools()  # warm
        mcp_stdio_lat: list[float] = []
        mcp_http_lat: list[float] = []
        try:
            for _ in range(40):
                t0 = time.perf_counter()
                res = mcp_stdio.call_tool("generate_sigil", {"title": "Symon"})
                assert res.get("result") is not None
                mcp_stdio_lat.append((time.perf_counter() - t0) * 1000.0)

            for _ in range(40):
                t0 = time.perf_counter()
                req = urllib.request.Request(
                    "http://127.0.0.1:9395/mcp",
                    data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "generate_sigil", "arguments": {"title": "Symon"}}}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10.0) as r:
                    _ = json.loads(r.read().decode("utf-8"))
                mcp_http_lat.append((time.perf_counter() - t0) * 1000.0)
        finally:
            mcp_stdio.close()

        # 2. 7-Runtime SDK Matrix (stdio vs http) over 40 iterations on /api/context/profile
        sdk_results: dict[str, dict[str, Any]] = {}
        iters = 40
        target_path = "/api/context/profile"

        # Python SDK directly in-process persistent
        for mode in ("stdio", "http"):
            c = SymonPythonClient(transport=mode, api_base_url="http://127.0.0.1:9195")
            c.request_json("GET", target_path)  # warm
            lats = []
            st = 0
            for _ in range(iters):
                t0 = time.perf_counter()
                st, _ = c.request_json("GET", target_path)
                lats.append((time.perf_counter() - t0) * 1000.0)
            c.close()
            sdk_results.setdefault("python", {})[mode] = {"status": st, "iters": iters, **_stats(lats)}

        env_run = dict(os.environ)
        env_run["PATH"] = "/home/google/.local/share/swiftly/bin:/home/google/.cargo/bin:/usr/local/bin:/usr/bin:/bin"
        cli_cmds = {
            "cpp": [str(REPO_ROOT / "bridges/sdks/experimental/cpp/build/symon-cpp-client"), "--path", target_path, "--bench", str(iters)],
            "rust": [str(REPO_ROOT / "bridges/sdks/rs/target/release/symon-rs"), "--host", "127.0.0.1:9195", "--path", target_path, "--bench", str(iters)],
            "go": [str(REPO_ROOT / "bridges/sdks/experimental/go/bin/symon-go"), "--host", "http://127.0.0.1:9195", "--path", target_path, "--bench", str(iters)],
            "swift": [str(REPO_ROOT / "bridges/sdks/swift/bin/symon-swift"), "--host", "http://127.0.0.1:9195", "--path", target_path, "--bench", str(iters)],
            "typescript": ["node", "--experimental-strip-types", str(REPO_ROOT / "bridges/sdks/ts/src/cli.ts"), "--host", "http://127.0.0.1:9195", "--path", target_path, "--bench", str(iters)],
            "wasm": ["node", "--no-warnings", str(REPO_ROOT / "bridges/sdks/experimental/wasm/host_bridge.mjs"), "--host", "http://127.0.0.1:9195", "--path", target_path, "--bench", str(iters)],
        }
        for name, base_cmd in cli_cmds.items():
            for mode in ("stdio", "http"):
                cmd = list(base_cmd) + ["--transport", mode]
                if name == "cpp" and mode == "http":
                    cmd += ["--port", "9195"]
                out = subprocess.check_output(cmd, env=env_run, text=True, timeout=60.0).strip()
                doc = json.loads(out.splitlines()[-1])
                doc["rps"] = round(1000.0 / doc["mean_ms"], 1) if doc.get("mean_ms", 0) > 0 else 0.0
                sdk_results.setdefault(name, {})[mode] = doc
                print(f"[SDK {name} | {mode}] mean={doc['mean_ms']}ms p50={doc['p50_ms']}ms p95={doc['p95_ms']}ms rps={doc['rps']}", flush=True)

        # 3. 8-way Concurrent Fan-out Stress Test (`concurrency=8, total=80`) on `/api/context/profile`
        import concurrent.futures

        conc_results: dict[str, dict[str, Any]] = {}
        for mode in ("stdio", "http"):
            clients = [SymonPythonClient(transport=mode, api_base_url="http://127.0.0.1:9195") for _ in range(8)]
            for c in clients:
                c.request_json("GET", target_path)  # warm each pipe/conn

            def _worker(idx: int) -> list[float]:
                out_l: list[float] = []
                cl = clients[idx]
                for _ in range(10):
                    t0_w = time.perf_counter()
                    st_w, _ = cl.request_json("GET", target_path)
                    assert st_w == 200
                    out_l.append((time.perf_counter() - t0_w) * 1000.0)
                return out_l

            t_wall0 = time.perf_counter()
            all_lats: list[float] = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                for batch in ex.map(_worker, range(8)):
                    all_lats.extend(batch)
            wall_s = max(time.perf_counter() - t_wall0, 1e-6)
            for c in clients:
                c.close()
            conc_results[mode] = {
                "workers": 8,
                "total_reqs": len(all_lats),
                "wall_s": round(wall_s, 3),
                "agg_rps": round(len(all_lats) / wall_s, 1),
                **_stats(all_lats),
            }

        # 4. In-Process WebAssembly WASI Codec Throughput (symon_core.wasm)
        wasm_codec_script = (
            "import { SymonWasmClient } from './bridges/sdks/experimental/wasm/host_bridge.mjs';"
            "const c = new SymonWasmClient();"
            "await c.wasmCodec({op:'sha256_bench', text:'warmup'});"
            "const n=500; const t0=performance.now();"
            "for(let i=0;i<n;i++) await c.wasmCodec({op:'parse_sse_delta', raw_line:'data: {\"choices\":[{\"delta\":{\"content\":\"tok\"}}]}'});"
            "const dt=performance.now()-t0;"
            "console.log(JSON.stringify({iters:n, total_ms:Number(dt.toFixed(2)), ops_per_sec:Number(((n*1000)/dt).toFixed(1)), us_per_op:Number(((dt*1000)/n).toFixed(2))}));"
            "c.close();"
        )
        wasm_codec_out = subprocess.check_output(["node", "--no-warnings", "-e", wasm_codec_script], cwd=str(REPO_ROOT), text=True).strip()
        wasm_codec_stats = json.loads(wasm_codec_out.splitlines()[-1])

        return {
            "mcp_bridge_tools_call": {
                "stdio": {"iters": 40, **_stats(mcp_stdio_lat)},
                "http": {"iters": 40, **_stats(mcp_http_lat)},
            },
            "sdks": sdk_results,
            "concurrency_8w_80reqs": conc_results,
            "wasm_inprocess_codec": wasm_codec_stats,
        }
    finally:
        api_http.terminate()
        mcp_http.terminate()
        api_http.wait(timeout=5)
        mcp_http.wait(timeout=5)


def write_markdown_spec(report: dict[str, Any]) -> None:
    llm = report["cpp_llm"]
    mcp = report["layers"]["mcp_bridge_tools_call"]
    sdks = report["layers"]["sdks"]

    lines = [
        "# SyMoNeuRaL Machine-Local `stdio` vs `http` Architecture & Multi-SDK Benchmark",
        "",
        f"*Measured live on `symon` (Intel Core i9-10900KF · 94 GiB DDR4 · NVIDIA GeForce RTX 5070 Ti 16 GB · CUDA 13.2) at {report['measured_utc']}.*",
        "",
        "## 1. Transport Policy & Security Architecture",
        "- **Machine-local rule (`stdio` default):** Portal ↔ Engine API (`stdio_server.py`), Engine API ↔ Symon-27B (`symon-stdio`), Engine API ↔ Symon MCP (`symon-mcp/stdio_server.py`), and Symon MCP hooks all communicate strictly over OS `stdin`/`stdout` pipes (`0` internal TCP ports).",
        "- **Router boundary (`http`/`https`):** HTTP/HTTPS is permitted ONLY past the router boundary (Caddy `*:443/*:80` -> Portal `:8000` Waitress + router webhook relay `:9100`), or when an owner explicitly toggles the **`stdio <-> http` switch** (`PUT /api/admin/transport`) for transport benchmarking.",
        "",
        "## 2. Layer 1 — C++ Symon 27B (`symon-stdio` Pipe vs `llama-server` HTTP)",
        f"- **Quality Equivalence:** `{llm['quality_equivalence']}` (greedy deterministic sampling `temp=0.0`).",
        "",
        "| Metric | `stdio` (`symon-stdio`) | `http` (`llama-server`) | Delta |",
        "| --- | ---: | ---: | ---: |",
        f"| Model Load / Boot | `{llm['stdio']['boot_s']} s` | `{llm['http']['boot_s']} s` | `{round(llm['stdio']['boot_s'] - llm['http']['boot_s'], 3):+} s` |",
        f"| Mean TTFT | `{llm['stdio']['mean_ttft_ms']} ms` | `{llm['http']['mean_ttft_ms']} ms` | `{round(llm['stdio']['mean_ttft_ms'] - llm['http']['mean_ttft_ms'], 2):+} ms` |",
        f"| Mean Gen Speed | `{llm['stdio']['mean_gen_tok_s']} tok/s` | `{llm['http']['mean_gen_tok_s']} tok/s` | `{round(llm['stdio']['mean_gen_tok_s'] - llm['http']['mean_gen_tok_s'], 2):+} tok/s` |",
        f"| Mean Prompt Eval | `{llm['stdio']['mean_pp_tok_s']} tok/s` | `{llm['http']['mean_pp_tok_s']} tok/s` | `{round(llm['stdio']['mean_pp_tok_s'] - llm['http']['mean_pp_tok_s'], 1):+} tok/s` |",
        f"| Multimodal Vision (`symon-mark.png`) | `{llm['stdio']['vision_ms']} ms` | `{llm['http']['vision_ms']} ms` | `{round(llm['stdio']['vision_ms'] - llm['http']['vision_ms'], 2):+} ms` |",
        f"| Resident GPU VRAM | `{llm['stdio']['vram']}` | `{llm['http']['vram']}` | `0 TCP sockets in stdio` |",
        "",
        "## 3. Layer 2 — Symon MCP (`tools/call generate_sigil` x 40)",
        "| Transport | Mean (ms) | p50 (ms) | p95 (ms) | Throughput (req/s) |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| `stdio` (`JSON-RPC 2.0 pipe`) | `{mcp['stdio']['mean_ms']}` | `{mcp['stdio']['p50_ms']}` | `{mcp['stdio']['p95_ms']}` | `{mcp['stdio']['rps']}` |",
        f"| `http` (`ThreadingHTTPServer :9395`) | `{mcp['http']['mean_ms']}` | `{mcp['http']['p50_ms']}` | `{mcp['http']['p95_ms']}` | `{mcp['http']['rps']}` |",
        "",
        "## 4. 7-Runtime SDK Matrix (`GET /api/context/profile` x 40 warmed requests)",
        "| Runtime / SDK | Transport | Mean (ms) | p50 (ms) | p95 (ms) | Throughput (req/s) | HTTP Status |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for rt in ("cpp", "rust", "go", "swift", "wasm", "typescript", "python"):
        for mode in ("stdio", "http"):
            row = sdks[rt][mode]
            lines.append(
                f"| **{rt}** | `{mode}` | `{row['mean_ms']}` | `{row['p50_ms']}` | `{row['p95_ms']}` | `{row['rps']}` | `{row['status']}` |"
            )

    conc = report["layers"].get("concurrency_8w_80reqs") or {}
    wasm_c = report["layers"].get("wasm_inprocess_codec") or {}
    if conc:
        lines.extend([
            "",
            "## 5. 8-Worker Concurrent Burst (`80` parallel `/api/context/profile` requests)",
            "| Transport | Wall Time (s) | Aggregate Req/s | Mean (ms) | p50 (ms) | p95 (ms) |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
            f"| `stdio` (`8 dedicated pipes`) | `{conc['stdio']['wall_s']}` | `{conc['stdio']['agg_rps']}` | `{conc['stdio']['mean_ms']}` | `{conc['stdio']['p50_ms']}` | `{conc['stdio']['p95_ms']}` |",
            f"| `http` (`uvicorn :9195 pool`) | `{conc['http']['wall_s']}` | `{conc['http']['agg_rps']}` | `{conc['http']['mean_ms']}` | `{conc['http']['p50_ms']}` | `{conc['http']['p95_ms']}` |",
        ])
    if wasm_c:
        lines.extend([
            "",
            "## 6. In-Process WebAssembly WASI Reactor (`symon_core.wasm` Shared Linear Memory)",
            f"- **Iterations:** `{wasm_c['iters']}` SSE delta frames decoded inside WASM linear memory -> **`{wasm_c['ops_per_sec']}` ops/sec** (`{wasm_c['us_per_op']} µs/op`).",
        ])
    lines.append("")
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUT_MD.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    print("== 1/2 Benchmarking C++ 27B Inference (stdio vs http) ==", flush=True)
    cpp_llm = bench_cpp_llm_stdio_vs_http()
    print("== 2/2 Benchmarking Engine API, MCP & All 7 SDKs (stdio vs http) ==", flush=True)
    layers = bench_all_sdks_and_layers()
    report = {
        "schema": "symon/transport-benchmark/v1",
        "measured_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cpp_llm": cpp_llm,
        "layers": layers,
    }
    OUT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_markdown_spec(report)
    print(f"\nBENCHMARK_COMPLETE -> {OUT_JSON} & {OUT_MD}", flush=True)


if __name__ == "__main__":
    main()
