#!/usr/bin/env python3
"""
training/symon-27b/benchmark_ultra_and_fair_queue.py
Empirical validation of:
  1. Optimized Ultra reasoning budget (floor=2048 default, 1.5x billing multiplier):
     Verifies reasoning quality (non-truncated answers + exact analytical verification)
     AND 3-way concurrency latency vs old 3,584-token floor (175.17s p95).
  2. Weighted Fair Queueing (2 Ultra + 2 Standard Chat arriving simultaneously):
     Verifies Standard Chat avoids 100s+ head-of-line starvation while Ultra lanes serialize cleanly.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO_ROOT = Path("/home/google/SymonStack")
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "engine" / "api"))
sys.path.insert(0, str(REPO_ROOT / "portal"))

from engine.api.hooks.auth_hook import AuthAccessHook  # noqa: E402
from engine.api.hooks.billing_hook import BillingLedgerHook  # noqa: E402
from portal.stdio_bridge import UdsAsgiProxyClient, _UnixHttpConnection  # noqa: E402

OUT_JSON = REPO_ROOT / "training" / "symon-27b" / "ultra_optimization_report.json"


def _call_chat(
    sock_path: Path,
    cookie_tok: str,
    *,
    prompt: str,
    reasoning_enabled: bool,
    reasoning_effort: str,
    max_tokens: int,
    label: str,
) -> dict[str, Any]:
    body = json.dumps({
        "model": "symon-27b",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "studio_mode": "chat",
        "reasoning_enabled": reasoning_enabled,
        "reasoning_effort": reasoning_effort,
        "use_open_mcp": False,
        "mcp_privacy_mode": "offline",
        "idempotency_key": f"ultraopt-{uuid.uuid4().hex[:14]}",
        "stream": True,
    }).encode("utf-8")
    t0 = time.perf_counter()
    conn = _UnixHttpConnection(sock_path, timeout=300.0)
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            body=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
                "Cookie": f"symon_session={cookie_tok}",
                "Origin": "https://symoneural.com",
            },
        )
        resp = conn.getresponse()
        if resp.status != 200:
            return {"label": label, "status": resp.status, "total_sec": round(time.perf_counter() - t0, 3), "error": resp.read().decode("utf-8", "replace")[:300]}
        ttft_ms = None
        finish_reason = None
        content_parts: list[str] = []
        reason_parts: list[str] = []
        usage: dict[str, Any] = {}
        while True:
            ln = resp.readline()
            if not ln:
                break
            s = ln.decode("utf-8", "replace").strip()
            if not s.startswith("data:"):
                continue
            pl = s[5:].strip()
            if pl == "[DONE]":
                break
            try:
                ev = json.loads(pl)
            except json.JSONDecodeError:
                continue
            ch = (ev.get("choices") or [{}])[0]
            if ch.get("finish_reason"):
                finish_reason = ch["finish_reason"]
            d = ch.get("delta") or {}
            rc = str(d.get("reasoning_content") or "")
            cc = str(d.get("content") or "")
            if rc or cc:
                if ttft_ms is None:
                    ttft_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                reason_parts.append(rc)
                content_parts.append(cc)
            if ev.get("usage"):
                usage = ev["usage"]
        return {
            "label": label,
            "status": 200,
            "total_sec": round(time.perf_counter() - t0, 3),
            "ttft_ms": ttft_ms,
            "finish_reason": finish_reason,
            "reasoning_chars": len("".join(reason_parts)),
            "content_text": "".join(content_parts).strip(),
            "raw_tokens": usage.get("total_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "billed_tokens": usage.get("billed_tokens"),
            "reasoning_multiplier": usage.get("reasoning_multiplier"),
        }
    finally:
        conn.close()


def main() -> None:
    tmp = tempfile.TemporaryDirectory(prefix="symon_ultra_opt_")
    td = Path(tmp.name)
    auth_db = td / "a.sqlite3"
    bill_db = td / "b.sqlite3"
    sock_path = td / "u.sock"

    ah = AuthAccessHook(auth_db)
    bh = BillingLedgerHook(bill_db)
    users = []
    for i in range(4):
        tok, u = ah.register_customer(f"ultra{i}@example.test", "StrongPass!123")
        bh.credit_tokens(user_id=u["id"], email=u["email"], tokens=50_000, kind="admin_grant")
        users.append({"tok": tok, "id": u["id"], "email": u["email"]})

    old_env = {
        k: os.environ.get(k)
        for k in ("SYMON_AUTH_DB", "SYMON_BILLING_DB", "SYMON_LOCAL_TRANSPORT", "SYMON_AUTOLOAD", "SYMON_CHAT_DEFAULT_BACKEND", "SYMON_API_UDS_PATH", "SYMON_BACKUP_AUTOSCHEDULE")
    }
    os.environ["SYMON_AUTH_DB"] = str(auth_db)
    os.environ["SYMON_BILLING_DB"] = str(bill_db)
    os.environ["SYMON_LOCAL_TRANSPORT"] = "uds"
    os.environ["SYMON_AUTOLOAD"] = "0"
    os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"
    os.environ["SYMON_API_UDS_PATH"] = str(sock_path)
    os.environ["SYMON_BACKUP_AUTOSCHEDULE"] = "0"

    uds = UdsAsgiProxyClient(socket_path=sock_path)
    try:
        uds.ensure_started(timeout=25.0)
        # Warmup GPU model
        w = _call_chat(sock_path, users[0]["tok"], prompt="Reply OK.", reasoning_enabled=False, reasoning_effort="off", max_tokens=16, label="warmup")
        print(f"[warmup] status={w['status']} total={w['total_sec']}s", flush=True)

        # 1. Reasoning Quality & Budget Evaluation (3 concurrent hard Ultra prompts, matching Phase C concurrency)
        quality_tasks = [
            {
                "id": "mod_arith",
                "prompt": "Find the remainder when 7^100 is divided by 13. Show Fermat's Little Theorem steps clearly and state the exact integer answer.",
                "check": lambda txt: bool(re.search(r"\b9\b", txt)),
            },
            {
                "id": "lock_invariant",
                "prompt": "In a single Python generator inside a FastAPI endpoint that mutates an outer variable `reservation_id = ''`, why does `if reservation_id:` raise `UnboundLocalError`, and what exact keyword fixes it?",
                "check": lambda txt: "nonlocal" in txt.lower(),
            },
            {
                "id": "comb_logic",
                "prompt": "How many distinct permutations of the word MISSISSIPPI exist? Show the multinomial factorial formula cleanly and state the exact integer result.",
                "check": lambda txt: "34650" in txt.replace(",", ""),
            },
        ]
        t_q0 = time.perf_counter()
        def _run_q(idx: int) -> dict[str, Any]:
            t = quality_tasks[idx]
            r = _call_chat(
                sock_path,
                users[idx]["tok"],
                prompt=t["prompt"],
                reasoning_enabled=True,
                reasoning_effort="ultra",
                max_tokens=640,
                label=t["id"],
            )
            r["quality_passed"] = (r.get("status") == 200 and r.get("finish_reason") == "stop" and bool(r.get("content_text")) and t["check"](r["content_text"]))
            return r

        with ThreadPoolExecutor(max_workers=3) as pool:
            q_res = list(pool.map(_run_q, range(3)))
        q_wall = round(time.perf_counter() - t_q0, 3)
        q_lats = sorted(float(r["total_sec"]) for r in q_res)
        print(
            f"[ultra_quality_3w] wall={q_wall}s p50={q_lats[1]}s p95={q_lats[-1]}s "
            f"passed={sum(1 for r in q_res if r['quality_passed'])}/3",
            flush=True,
        )
        for r in q_res:
            print(f"  -> {r['label']}: {r['total_sec']}s finish={r['finish_reason']} raw={r['raw_tokens']} billed={r['billed_tokens']} (x{r['reasoning_multiplier']}) quality={r['quality_passed']}", flush=True)

        # 2. Fair Weighted Queue Check: 2 Ultra + 2 Standard arrive at EXACT same time
        barrier = threading.Barrier(4)
        def _run_mixed(idx: int) -> dict[str, Any]:
            barrier.wait()
            if idx < 2:
                return _call_chat(
                    sock_path,
                    users[idx]["tok"],
                    prompt=f"Prove why SQLite WAL BEGIN IMMEDIATE prevents double-spend under concurrent HTTP checkout #{idx}. Keep proof crisp.",
                    reasoning_enabled=True,
                    reasoning_effort="ultra",
                    max_tokens=640,
                    label=f"ultra_{idx}",
                )
            return _call_chat(
                sock_path,
                users[idx]["tok"],
                prompt=f"Give 2 bullet points on hybrid UDS IPC benefits #{idx}.",
                reasoning_enabled=False,
                reasoning_effort="off",
                max_tokens=120,
                label=f"std_{idx}",
            )

        t_m0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            m_res = list(pool.map(_run_mixed, range(4)))
        m_wall = round(time.perf_counter() - t_m0, 3)
        std_lats = [r["total_sec"] for r in m_res if r["label"].startswith("std_")]
        ultra_lats = [r["total_sec"] for r in m_res if r["label"].startswith("ultra_")]
        print(f"[fair_queue_mix] wall={m_wall}s std_lats={std_lats} ultra_lats={ultra_lats}", flush=True)

        st_q, _hq, q_raw = uds.request_bytes(method="GET", path="/api/chat/queue", timeout=5.0)
        q_snap = json.loads(q_raw.decode("utf-8")) if st_q == 200 else {}
    finally:
        uds.close()
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # Ledger invariant check
    client_billed = sum(int(r.get("billed_tokens") or 0) for r in ([w] + q_res + m_res) if r.get("status") == 200)
    db_debits = 0
    for u in users:
        led = bh.get_ledger(user_id=u["id"], limit=50)
        db_debits += sum(-int(e["delta_tokens"]) for e in led if int(e["delta_tokens"]) < 0)

    out = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "ultra_quality_3w": {
            "wall_sec": q_wall,
            "latency_p50_sec": q_lats[1],
            "latency_p95_sec": q_lats[-1],
            "quality_passed": f"{sum(1 for r in q_res if r['quality_passed'])}/{len(q_res)}",
            "results": [{k: v for k, v in r.items() if k != "content_text"} | {"reply_preview": r.get("content_text", "")[:140]} for r in q_res],
        },
        "fair_queue_mix_2ultra_2std": {
            "wall_sec": m_wall,
            "standard_latencies_sec": std_lats,
            "ultra_latencies_sec": ultra_lats,
            "queue_snapshot": q_snap,
        },
        "billing_audit": {
            "client_billed_sum": client_billed,
            "db_debits_sum": db_debits,
            "exact_match": client_billed == db_debits,
        },
    }
    OUT_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    tmp.cleanup()
    print(f"Wrote {OUT_JSON} (billing exact_match={client_billed == db_debits})")


if __name__ == "__main__":
    main()
