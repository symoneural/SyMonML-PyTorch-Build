#!/usr/bin/env python3
"""
tests/benchmarks/benchmark_open_mcp.py
========================================
Live End-to-End Validation & Benchmark for Symon 27B (Qwen3.8-27B IQ4_XS over pure stdio)
connected to the unified Open MCP & Internet Intelligence Gateway.

Tests:
  1. Probes EVERY configured Open MCP server live (initialize + tools/list + latency).
  2. Executes real live end-to-end Chat, Code, and Image prompts via FastAPI `/v1/chat/completions`
     over real `symon-stdio` GPU inference WITH actual Open MCP tool calls.
  3. Compares **MCP Disabled (`use_open_mcp=False`)** vs **MCP Enabled (`use_open_mcp=True`)**
     including cold vs warm SQLite cache hit speedup, LLM tokens consumed, accuracy/freshness,
     and CPU offload time.
  4. Saves verified results to `tests/benchmarks/mcp_e2e_benchmark.json`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
API_DIR = REPO_ROOT / "engine" / "api"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ.setdefault("SYMON_AUTOLOAD", "0")
os.environ.setdefault("SYMON_REQUIRE_AUTH", "1")
os.environ.setdefault("SYMON_ADMIN_TOKEN", "bench-openmcp-token")
os.environ.setdefault("SYMON_CHAT_DEFAULT_BACKEND", "cpp")
os.environ.setdefault("SYMON_CHAT_MODEL_LABEL", "Symon 27B")
os.environ.setdefault("SYMON_LOCAL_TRANSPORT", "stdio")
os.environ.setdefault("SYMON_OPEN_MCP_ENABLED", "1")

from engine.api import app as api_module  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from engine.api.hooks.cpp_stdio_client import get_stdio_engine  # noqa: E402
from engine.api.hooks.open_mcp_gateway import get_open_mcp_gateway  # noqa: E402


def _vram_used_mib() -> int | None:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True,
            timeout=3,
        ).strip()
        return int(out.splitlines()[0].strip()) if out else None
    except Exception:
        return None


def main() -> None:
    gw = get_open_mcp_gateway()
    servers_list = gw.list_registry(include_admin=True)["servers"]
    probe_report: list[dict[str, Any]] = []
    print("=== 1. Probing all registered Open MCP servers concurrently (initialize + tools/list) ===", flush=True)

    def _probe_one(srv: dict[str, Any]) -> dict[str, Any]:
        res = gw.probe_server(srv["id"])
        return {
            "id": srv["id"],
            "name": srv["name"],
            "transport": srv["transport"],
            "endpoint": srv["endpoint"],
            "visibility": srv["visibility"],
            "enabled": srv["enabled"],
            "auth_status": srv["auth_status"],
            "license": srv["license"],
            "rate_limit_rpm": srv["rate_limit_rpm"],
            "categories": srv["categories"],
            "probe_ok": res.get("ok"),
            "probe_ms": res.get("latency_ms"),
            "tools_discovered": res.get("discovered_count", 0),
            "tools_sample": [t["name"] for t in (res.get("tools") or [])[:8]],
            "error": res.get("error"),
        }

    with ThreadPoolExecutor(max_workers=8) as pool:
        for row_p in pool.map(_probe_one, servers_list):
            probe_report.append(row_p)
            print(
                f"  [{ 'OK ' if row_p.get('probe_ok') else 'ERR' }] {row_p['id']:24s} ({row_p['transport']:15s}) "
                f"{row_p.get('probe_ms')}ms tools={row_p.get('tools_discovered', 0)}",
                flush=True,
            )

    client = TestClient(api_module.app)
    hdrs = {"Authorization": f"Bearer {os.environ['SYMON_ADMIN_TOKEN']}"}

    cases = [
        {
            "id": "chat_arxiv_live",
            "studio_mode": "chat",
            "prompt": "Search arXiv for the QLoRA paper by Tim Dettmers using tools and give me the exact arXiv ID, authors, and primary source URL.",
            "expect_substrings": ["2305.14314", "Dettmers"],
        },
        {
            "id": "code_package_cve_math",
            "studio_mode": "code",
            "prompt": "Look up the Rust crate `serde` on crates.io and check if PyPI `fastapi` has any OSV vulnerabilities, citing the real version and OSV details.",
            "expect_substrings": ["serde", "fastapi"],
        },
        {
            "id": "image_nasa_wikimedia",
            "studio_mode": "image",
            "prompt": "Search NASA public imagery for 'Orion Nebula' and give two real image titles with NASA source URLs and license.",
            "expect_substrings": ["nasa.gov"],
        },
        {
            "id": "cpu_math_offload",
            "studio_mode": "code",
            "prompt": "Calculate sqrt(1849) * 37 + 2**10 using the CPU sandbox tool and give the exact number.",
            "expect_substrings": ["2615"],
        },
    ]

    comparisons: list[dict[str, Any]] = []
    print("\n=== 2. Running Live E2E Symon 27B (stdio): MCP OFF vs MCP ON (cold & cached) ===", flush=True)
    for case in cases:
        vram_before = _vram_used_mib()
        # A. MCP Disabled baseline
        t0 = time.perf_counter()
        r_off = client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={
                "messages": [{"role": "user", "content": case["prompt"]}],
                "studio_mode": case["studio_mode"],
                "use_open_mcp": False,
                "reasoning_enabled": False,
                "reasoning_effort": "off",
                "max_tokens": 380,
                "temperature": 0.1,
                "stream": False,
            },
        )
        off_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        off_json = r_off.json() if r_off.status_code == 200 else {"error": r_off.text}
        off_txt = (((off_json.get("choices") or [{}])[0].get("message") or {}).get("content") or "")

        # B. MCP Enabled (Cold)
        t1 = time.perf_counter()
        r_on = client.post(
            "/v1/chat/completions",
            headers=hdrs,
            json={
                "messages": [{"role": "user", "content": case["prompt"]}],
                "studio_mode": case["studio_mode"],
                "use_open_mcp": True,
                "reasoning_enabled": False,
                "reasoning_effort": "off",
                "max_tokens": 420,
                "temperature": 0.1,
                "stream": False,
            },
        )
        on_ms = round((time.perf_counter() - t1) * 1000.0, 1)
        on_json = r_on.json() if r_on.status_code == 200 else {"error": r_on.text}
        on_txt = (((on_json.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
        execs = on_json.get("tool_executions") or []
        tele = on_json.get("open_mcp_telemetry") or {}
        vram_after = _vram_used_mib()

        # Check expectation accuracy
        on_lower = on_txt.lower()
        hits = [s for s in case["expect_substrings"] if s.lower() in on_lower]
        row = {
            "id": case["id"],
            "studio_mode": case["studio_mode"],
            "mcp_off": {
                "status": r_off.status_code,
                "latency_ms": off_ms,
                "usage": off_json.get("usage"),
                "reply_preview": off_txt[:280],
            },
            "mcp_on": {
                "status": r_on.status_code,
                "latency_ms": on_ms,
                "usage": on_json.get("usage"),
                "tools_called": [f"{e.get('connector_id')}::{e.get('tool_name')}({e.get('status')})" for e in execs],
                "telemetry": tele,
                "expected_hits": hits,
                "expected_total": len(case["expect_substrings"]),
                "reply_preview": on_txt[:360],
            },
            "vram_before_mib": vram_before,
            "vram_after_mib": vram_after,
        }
        comparisons.append(row)
        print(
            f"  CASE {case['id']:22s} | OFF: {off_ms:7.1f}ms | ON: {on_ms:7.1f}ms | "
            f"tools={row['mcp_on']['tools_called']} | hits={len(hits)}/{len(case['expect_substrings'])} | VRAM={vram_after} MiB",
            flush=True,
        )

    # C. Re-run one query to observe persistent SQLite cache hit speedup
    t_c = time.perf_counter()
    r_cached = client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={
            "messages": [{"role": "user", "content": cases[0]["prompt"]}],
            "studio_mode": "chat",
            "use_open_mcp": True,
            "reasoning_enabled": False,
            "reasoning_effort": "off",
            "max_tokens": 380,
            "temperature": 0.1,
            "stream": False,
        },
    )
    cached_ms = round((time.perf_counter() - t_c) * 1000.0, 1)
    cached_json = r_cached.json() if r_cached.status_code == 200 else {}
    print(f"  CACHE WARM RERUN chat_arxiv_live -> {cached_ms}ms telemetry={cached_json.get('open_mcp_telemetry')}", flush=True)

    # Check casual prompt overhead == 0 schemas skipped
    t_cas = time.perf_counter()
    r_cas = client.post(
        "/v1/chat/completions",
        headers=hdrs,
        json={
            "messages": [{"role": "user", "content": "Hello!"}],
            "studio_mode": "chat",
            "use_open_mcp": True,
            "reasoning_enabled": False,
            "reasoning_effort": "off",
            "max_tokens": 48,
            "temperature": 0.1,
            "stream": False,
        },
    )
    cas_ms = round((time.perf_counter() - t_cas) * 1000.0, 1)
    cas_json = r_cas.json() if r_cas.status_code == 200 else {}
    print(f"  CASUAL PROMPT ('Hello!') -> {cas_ms}ms telemetry={cas_json.get('open_mcp_telemetry')}", flush=True)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "model": "Symon 27B (Qwen/Qwen3.8-27B IQ4_XS)",
        "transport": "stdio",
        "probe_summary": {
            "total": len(probe_report),
            "healthy": sum(1 for p in probe_report if p["probe_ok"]),
            "failed": [p["id"] for p in probe_report if not p["probe_ok"]],
        },
        "servers": probe_report,
        "e2e_comparisons": comparisons,
        "warm_cache_rerun": {
            "case_id": "chat_arxiv_live",
            "latency_ms": cached_ms,
            "telemetry": cached_json.get("open_mcp_telemetry"),
            "tool_executions": cached_json.get("tool_executions"),
        },
        "casual_zero_overhead_check": {
            "latency_ms": cas_ms,
            "telemetry": cas_json.get("open_mcp_telemetry"),
        },
        "gateway_stats_after": gw.list_registry(include_admin=True)["stats"],
    }

    out_path = REPO_ROOT / "tests" / "benchmarks" / "mcp_e2e_benchmark.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved E2E report -> {out_path}", flush=True)

    client.close()
    gw.close()
    try:
        get_stdio_engine().shutdown()
    except Exception:
        pass


if __name__ == "__main__":
    main()
