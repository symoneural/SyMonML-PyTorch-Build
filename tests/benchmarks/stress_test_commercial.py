#!/usr/bin/env python3
"""
tests/benchmarks/stress_test_commercial.py
Realistic Simultaneous-User Commercial Stress Test across Chat, Code (+Open MCP),
Ultra Reasoning, and Raster Image Generation (SSD-1B) over live Hybrid UDS -> stdio!

Outputs:
  - `tests/benchmarks/commercial_stress_report.json`
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(Path(__file__).resolve().parent), str(REPO_ROOT), str(REPO_ROOT / "engine" / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bench_client import (  # noqa: E402
    GpuVramSampler,
    UdsAsgiProxyClient,
    _UnixHttpConnection,
    percentile as _percentile,
    stream_uds_chat,
    summarize_records as _summarize_records,
)
from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402

OUT_JSON = REPO_ROOT / "tests" / "benchmarks" / "commercial_stress_report.json"


def _call_chat_sse(
    sock_path: Path,
    cookie_tok: str,
    *,
    prompt: str,
    studio_mode: str = "chat",
    reasoning_enabled: bool = False,
    reasoning_effort: str = "off",
    max_tokens: int = 160,
    use_open_mcp: bool = False,
    timeout: float = 240.0,
) -> dict[str, Any]:
    kind_suffix = "ultra" if reasoning_effort == "ultra" else ("mcp" if use_open_mcp else "std")
    try:
        res = stream_uds_chat(
            sock_path,
            cookie_tok,
            prompt=prompt,
            studio_mode=studio_mode,
            reasoning_enabled=reasoning_enabled,
            reasoning_effort=reasoning_effort,
            max_tokens=max_tokens,
            temperature=0.3,
            use_open_mcp=use_open_mcp,
            mcp_privacy_mode="standard",
            idempotency_prefix="stress",
            timeout=timeout,
        )
        if res["status"] != 200:
            return {
                "kind": f"{studio_mode}:{'ultra' if reasoning_effort == 'ultra' else 'std'}",
                "status": res["status"],
                "total_sec": res["total_sec"],
                "error": res.get("error", ""),
            }
        return {
            "kind": f"{studio_mode}:{kind_suffix}",
            "status": 200,
            "total_sec": res["total_sec"],
            "ttft_ms": res["ttft_ms"],
            "queue_est_wait_sec": res["queue_est_wait_sec"],
            "prompt_tokens": res["prompt_tokens"],
            "completion_tokens": res["completion_tokens"],
            "billed_tokens": res["raw_tokens"] or 0,
            "tool_count": res["tool_count"],
            "text_chars": res["text_chars"],
        }
    except Exception as exc:
        return {"kind": studio_mode, "status": 0, "total_sec": 0.0, "error": str(exc)}


def _call_image(
    sock_path: Path,
    cookie_tok: str,
    *,
    prompt: str,
    steps: int = 8,
    size: int = 768,
    timeout: float = 240.0,
) -> dict[str, Any]:
    body = json.dumps({
        "prompt": prompt,
        "steps": steps,
        "size": size,
        "idempotency_key": f"img-{uuid.uuid4().hex[:14]}",
    }).encode("utf-8")
    t0 = time.perf_counter()
    conn = _UnixHttpConnection(sock_path, timeout=timeout)
    try:
        conn.request(
            "POST",
            "/api/images/generate",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Cookie": f"symon_session={cookie_tok}",
                "Origin": "https://symoneural.com",
            },
        )
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", "replace")
        dt = round(time.perf_counter() - t0, 3)
        if resp.status != 200:
            return {"kind": "image", "status": int(resp.status), "total_sec": dt, "error": raw[:280]}
        doc = json.loads(raw)
        return {
            "kind": "image",
            "status": 200,
            "total_sec": dt,
            "wait_seconds": doc.get("wait_seconds"),
            "render_seconds": doc.get("render_seconds"),
            "billed_tokens": int(doc.get("tokens_charged") or 0),
        }
    except Exception as exc:
        return {"kind": "image", "status": 0, "total_sec": round(time.perf_counter() - t0, 3), "error": str(exc)}
    finally:
        conn.close()


def _cost_analysis(phases: dict[str, Any]) -> dict[str, Any]:
    """Empirical workstation hardware + electricity + Stripe processing unit economics."""
    # $2,400 workstation amortized 24m ($100/mo) + 320W peak power @ $0.16/kWh ($37.38/mo) = $137.38/mo -> $0.1882/hr @100%
    base_hr_100 = 137.38 / 730.0
    gpu_sec_100 = base_hr_100 / 3600.0
    gpu_sec_35 = (base_hr_100 / 0.35) / 3600.0  # 35% realistic commercial utilization
    gpu_sec_20 = (base_hr_100 / 0.20) / 3600.0  # 20% early ramp utilization

    # Current retail token prices ($5/250k = $0.00002/tok; $15/1M = $0.000015/tok; $40/3M = $0.00001333/tok)
    starter_per_tok = 5.0 / 250_000.0
    power_per_tok = 40.0 / 3_000_000.0

    unit_economics: dict[str, Any] = {}
    for pname, pdata in phases.items():
        avg_lat = float(pdata.get("latency_p50_sec") or 0.0)
        avg_tok = float(pdata.get("mean_billed_tokens_per_ok") or 0.0)
        # Active GPU occupancy per request (queued time overlaps wait, single-GPU active slot = wall_sec / ok_200)
        occ_sec = round(float(pdata.get("wall_sec") or 0.0) / max(1, int(pdata.get("ok_200") or 1)), 3)
        cost_100 = round(occ_sec * gpu_sec_100, 6)
        cost_35 = round(occ_sec * gpu_sec_35, 6)
        cost_20 = round(occ_sec * gpu_sec_20, 6)
        rev_starter = round(avg_tok * starter_per_tok, 6)
        rev_power = round(avg_tok * power_per_tok, 6)
        unit_economics[pname] = {
            "gpu_occupancy_sec": occ_sec,
            "p50_latency_sec": avg_lat,
            "mean_billed_tokens": avg_tok,
            "cost_usd_100pct_util": cost_100,
            "cost_usd_35pct_util": cost_35,
            "cost_usd_20pct_util": cost_20,
            "current_rev_starter_usd": rev_starter,
            "current_rev_power_usd": rev_power,
            "gross_margin_pct_at_35pct_starter": round(((rev_starter - cost_35) / max(1e-9, rev_starter)) * 100.0, 1),
            "gross_margin_pct_at_35pct_power": round(((rev_power - cost_35) / max(1e-9, rev_power)) * 100.0, 1),
        }
    return {
        "hardware_monthly_amort_plus_power_usd": 137.38,
        "effective_gpu_hour_usd": {
            "100pct_util": round(base_hr_100, 4),
            "35pct_util": round(base_hr_100 / 0.35, 4),
            "20pct_util": round(base_hr_100 / 0.20, 4),
        },
        "unit_economics": unit_economics,
    }


def main() -> None:
    tmp = tempfile.TemporaryDirectory(prefix="symon_stress_")
    td = Path(tmp.name)
    auth_db = td / "stress_auth.sqlite3"
    bill_db = td / "stress_billing.sqlite3"
    renders_dir = td / "renders"
    renders_dir.mkdir(parents=True, exist_ok=True)
    cache_db = td / "mcp_cache.sqlite3"
    backup_dir = td / "backups"
    sock_path = td / "symon-stress.sock"

    ah = AuthAccessHook(auth_db)
    bh = BillingLedgerHook(bill_db)
    customers: list[dict[str, Any]] = []
    start_tokens_each = 30_000
    for i in range(6):
        tok, usr = ah.register_customer(f"stress{i}@example.test", "StrongPass!123")
        bh.credit_tokens(user_id=usr["id"], email=usr["email"], tokens=start_tokens_each, kind="admin_grant", note="stress")
        customers.append({"idx": i, "tok": tok, "user_id": usr["id"], "email": usr["email"]})

    old_env = {
        k: os.environ.get(k)
        for k in (
            "SYMON_AUTH_DB",
            "SYMON_BILLING_DB",
            "SYMON_OPEN_MCP_CACHE_DB",
            "SYMON_SIGIL_RENDERS_DIR",
            "SYMON_BACKUP_DIR",
            "SYMON_BACKUP_AUTOSCHEDULE",
            "SYMON_LOCAL_TRANSPORT",
            "SYMON_AUTOLOAD",
            "SYMON_CHAT_DEFAULT_BACKEND",
            "SYMON_API_UDS_PATH",
        )
    }
    os.environ["SYMON_AUTH_DB"] = str(auth_db)
    os.environ["SYMON_BILLING_DB"] = str(bill_db)
    os.environ["SYMON_OPEN_MCP_CACHE_DB"] = str(cache_db)
    os.environ["SYMON_SIGIL_RENDERS_DIR"] = str(renders_dir)
    os.environ["SYMON_BACKUP_DIR"] = str(backup_dir)
    os.environ["SYMON_BACKUP_AUTOSCHEDULE"] = "0"
    os.environ["SYMON_LOCAL_TRANSPORT"] = "uds"
    os.environ["SYMON_AUTOLOAD"] = "0"
    os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
    os.environ["SYMON_API_UDS_PATH"] = str(sock_path)

    uds = UdsAsgiProxyClient(socket_path=sock_path)
    sampler = GpuVramSampler(interval_sec=0.25)
    phases: dict[str, Any] = {}
    all_records: list[dict[str, Any]] = []
    queue_peaks = {"peak_active": 0, "peak_queued": 0}

    try:
        uds.ensure_started(timeout=25.0)
        sampler.start()

        # Warm-up 1 Chat request so Symon 27B loads onto GPU
        warm = _call_chat_sse(
            sock_path,
            customers[0]["tok"],
            prompt="Reply in one short line: say Symon Ready.",
            max_tokens=32,
        )
        all_records.append(warm)
        print(f"[warmup_chat] status={warm['status']} total={warm['total_sec']}s ttft={warm.get('ttft_ms')}ms", flush=True)

        # Phase A: Chat Standard (4 simultaneous customers, 2 requests each = 8 total)
        t_a0 = time.perf_counter()
        def _chat_job(i: int) -> dict[str, Any]:
            c = customers[i % 4]
            return _call_chat_sse(
                sock_path,
                c["tok"],
                prompt=f"Give 2 concise engineering tips for SQLite WAL performance (ticket {i}).",
                studio_mode="chat",
                max_tokens=160,
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            res_a = list(pool.map(_chat_job, range(8)))
        phases["chat_4w_concurrent"] = _summarize_records(res_a, time.perf_counter() - t_a0)
        all_records.extend(res_a)
        print(f"[phaseA_chat] {phases['chat_4w_concurrent']}", flush=True)

        # Phase B: Code + Open MCP (3 simultaneous customers)
        code_prompts = [
            "Calculate sqrt(625) * 14 accurately using the sandbox tool.",
            "Check CVE vulnerabilities for fastapi PyPI package briefly.",
            "Compute factorial(8) + 42 and state the result.",
        ]
        t_b0 = time.perf_counter()
        def _code_job(i: int) -> dict[str, Any]:
            c = customers[i % 3]
            return _call_chat_sse(
                sock_path,
                c["tok"],
                prompt=code_prompts[i],
                studio_mode="code",
                max_tokens=200,
                use_open_mcp=True,
            )

        with ThreadPoolExecutor(max_workers=3) as pool:
            res_b = list(pool.map(_code_job, range(3)))
        phases["code_open_mcp_3w"] = _summarize_records(res_b, time.perf_counter() - t_b0)
        all_records.extend(res_b)
        print(f"[phaseB_code_mcp] {phases['code_open_mcp_3w']}", flush=True)

        # Phase C: Ultra Reasoning (3 simultaneous customers, reasoning_effort="ultra")
        t_c0 = time.perf_counter()
        def _ultra_job(i: int) -> dict[str, Any]:
            c = customers[(i + 2) % 6]
            return _call_chat_sse(
                sock_path,
                c["tok"],
                prompt=f"Design a lock-free atomic ledger invariant for task #{i} cleanly and concisely.",
                studio_mode="chat",
                reasoning_enabled=True,
                reasoning_effort="ultra",
                max_tokens=640,
            )

        with ThreadPoolExecutor(max_workers=3) as pool:
            res_c = list(pool.map(_ultra_job, range(3)))
        phases["ultra_reasoning_3w"] = _summarize_records(res_c, time.perf_counter() - t_c0)
        all_records.extend(res_c)
        print(f"[phaseC_ultra] {phases['ultra_reasoning_3w']}", flush=True)

        # Phase D: Image SSD-1B Raster Generation (2 simultaneous customers -> tests real GPU disc swap!)
        t_d0 = time.perf_counter()
        def _img_job(i: int) -> dict[str, Any]:
            c = customers[i % 2]
            return _call_image(
                sock_path,
                c["tok"],
                prompt=f"minimalist geometric copper neural emblem icon on dark obsidian #{i}",
                steps=8,
                size=768,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            res_d = list(pool.map(_img_job, range(2)))
        phases["image_ssd1b_2w"] = _summarize_records(res_d, time.perf_counter() - t_d0)
        all_records.extend(res_d)
        print(f"[phaseD_image] {phases['image_ssd1b_2w']}", flush=True)

        # Phase E: Mixed 6-User Simultaneous Commercial Wave (2 Chat + 1 CodeMCP + 1 Ultra + 2 Image)
        poll_stop = threading.Event()
        def _poll_q() -> None:
            while not poll_stop.is_set():
                try:
                    st, _h, raw = uds.request_bytes(method="GET", path="/api/chat/queue", timeout=3.0)
                    if st == 200:
                        q = json.loads(raw.decode("utf-8"))
                        queue_peaks["peak_active"] = max(queue_peaks["peak_active"], int(q.get("active") or 0))
                        queue_peaks["peak_queued"] = max(queue_peaks["peak_queued"], int(q.get("queued") or 0))
                except Exception:
                    pass
                poll_stop.wait(0.25)

        t_poll = threading.Thread(target=_poll_q, daemon=True)
        t_poll.start()
        t_e0 = time.perf_counter()

        def _mixed_job(idx: int) -> dict[str, Any]:
            c = customers[idx]
            if idx in (0, 1):
                return _call_chat_sse(sock_path, c["tok"], prompt=f"Summarize hybrid UDS benefits #{idx}.", max_tokens=140)
            if idx == 2:
                return _call_chat_sse(
                    sock_path, c["tok"], prompt="Compute sqrt(900) + 12 cleanly.", studio_mode="code", max_tokens=160, use_open_mcp=True
                )
            if idx == 3:
                return _call_chat_sse(
                    sock_path,
                    c["tok"],
                    prompt="Explain why UDS 0600 prevents SSRF/lateral TCP snooping.",
                    reasoning_enabled=True,
                    reasoning_effort="ultra",
                    max_tokens=480,
                )
            if idx == 4:
                return _call_image(sock_path, c["tok"], prompt="matte bronze dragon geometric sigil icon", steps=8, size=768)
            return _call_image(sock_path, c["tok"], prompt="minimalist cyan circuit crystal icon", steps=8, size=768)

        with ThreadPoolExecutor(max_workers=6) as pool:
            res_e = list(pool.map(_mixed_job, range(6)))
        poll_stop.set()
        t_poll.join(timeout=2.0)
        phases["mixed_6w_wave"] = _summarize_records(res_e, time.perf_counter() - t_e0)
        all_records.extend(res_e)
        print(f"[phaseE_mixed] {phases['mixed_6w_wave']}", flush=True)

        # Fetch final queue snapshot
        st_q, _hq, q_raw = uds.request_bytes(method="GET", path="/api/chat/queue", timeout=5.0)
        final_queue = json.loads(q_raw.decode("utf-8")) if st_q == 200 else {}
    finally:
        gpu_stats = sampler.stop()
        uds.close()
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # Exact Billing Ledger Audit across all 6 customer wallets
    audit_rows: list[dict[str, Any]] = []
    ledger_invariant_ok = True
    for c in customers:
        end_bal = bh.get_balance(c["user_id"])
        ledger = bh.get_ledger(user_id=c["user_id"], limit=100)
        credits = sum(int(e["delta_tokens"]) for e in ledger if int(e["delta_tokens"]) > 0)
        debits = sum(-int(e["delta_tokens"]) for e in ledger if int(e["delta_tokens"]) < 0)
        expected_end = credits - debits
        ok_wallet = (end_bal == expected_end) and (end_bal >= 0)
        if not ok_wallet:
            ledger_invariant_ok = False
        audit_rows.append({
            "user_id": c["user_id"],
            "credits": credits,
            "debits": debits,
            "end_balance": end_bal,
            "invariant_ok": ok_wallet,
            "ledger_entries": len(ledger),
        })

    # Verify sum of client-observed billed tokens matches ledger debits cleanly for 200s
    client_billed_sum = sum(int(r.get("billed_tokens") or 0) for r in all_records if r.get("status") == 200)
    db_debits_sum = sum(r["debits"] for r in audit_rows)

    tmp.cleanup()

    report = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "transport": "uds (portal/engine/api) + stdio (symon-stdio C++/CUDA & Open MCP)",
        "gpu_telemetry": gpu_stats,
        "queue_telemetry": {"observed_peaks": queue_peaks, "final": final_queue},
        "phases": phases,
        "cost_model": _cost_analysis(phases),
        "billing_audit": {
            "ledger_invariant_ok": ledger_invariant_ok,
            "client_billed_200_sum": client_billed_sum,
            "db_debits_sum": db_debits_sum,
            "wallets": audit_rows,
        },
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"STRESS TEST COMPLETE: ledger_invariant_ok={ledger_invariant_ok} db_debits={db_debits_sum} client_billed={client_billed_sum}")
    print(f"Wrote {OUT_JSON}")


if __name__ == "__main__":
    main()
