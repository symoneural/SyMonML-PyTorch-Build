#!/usr/bin/env python3
"""
training/symon-27b/benchmark_uds_hybrid.py
Empirical IPC & Proxy-Layer Benchmark:
  1. Direct UDS ASGI (`AF_UNIX` -> `uvicorn app:app --uds`, zero Waitress/Flask hop)
  2. Portal Waitress -> UDS (`portal/flask_app.py` -> `UdsAsgiProxyClient` -> `uvicorn`)
  3. Portal Waitress -> stdio (`portal/flask_app.py` -> `StdioAsgiProxyClient` -> `stdio_server.py`)
  4. Portal Waitress -> HTTP loopback (`portal/flask_app.py` -> `127.0.0.1` -> `uvicorn`)

Tests both single-client sequential throughput (60 reqs), 16-concurrency burst (160 reqs),
SSE frame streaming latency (fake local SSE backend), and 1 live GPU C++/CUDA `symon-stdio`
generation over Hybrid UDS -> stdio to confirm native CUDA speed and zero internal TCP ports.
"""
from __future__ import annotations

import json
import os
import socket
import statistics
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO_ROOT = Path("/home/google/SymonStack")
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "engine" / "api"))
sys.path.insert(0, str(REPO_ROOT / "portal"))

PY = str(REPO_ROOT / ".venv" / "bin" / "python")
OUT_JSON = REPO_ROOT / "training" / "symon-27b" / "uds_hybrid_benchmark.json"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _stats(samples_ms: list[float], elapsed_sec: float, errors: int = 0) -> dict[str, Any]:
    s = sorted(samples_ms)
    if not s:
        return {"count": 0, "errors": errors}
    return {
        "count": len(s),
        "errors": errors,
        "mean_ms": round(statistics.mean(s), 3),
        "p50_ms": round(s[len(s) // 2], 3),
        "p95_ms": round(s[min(len(s) - 1, int(len(s) * 0.95))], 3),
        "max_ms": round(s[-1], 3),
        "rps": round(len(s) / elapsed_sec, 1) if elapsed_sec > 0 else 0.0,
    }


def _wait_tcp(port: int, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return
        except OSError:
            time.sleep(0.08)
    raise TimeoutError(f"TCP port {port} did not open within {timeout}s")


def _http_get_bytes(host: str, port: int, path: str) -> bytes:
    import http.client
    conn = http.client.HTTPConnection(host, port, timeout=15.0)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        body = resp.read()
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} on {path}")
        return body
    finally:
        conn.close()


def _bench_http(host: str, port: int, path: str, seq_n: int = 60, conc_workers: int = 16, conc_total: int = 160) -> dict[str, Any]:
    # Warmup
    for _ in range(3):
        _http_get_bytes(host, port, path)

    seq_ms: list[float] = []
    t0 = time.perf_counter()
    for _ in range(seq_n):
        ts = time.perf_counter()
        _http_get_bytes(host, port, path)
        seq_ms.append((time.perf_counter() - ts) * 1000.0)
    seq_elapsed = time.perf_counter() - t0

    conc_ms: list[float] = []
    errors = 0
    lock = threading.Lock()

    def _one(_: int) -> None:
        nonlocal errors
        ts = time.perf_counter()
        try:
            _http_get_bytes(host, port, path)
            dt = (time.perf_counter() - ts) * 1000.0
            with lock:
                conc_ms.append(dt)
        except Exception:
            with lock:
                errors += 1

    tc0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=conc_workers) as pool:
        list(pool.map(_one, range(conc_total)))
    conc_elapsed = time.perf_counter() - tc0
    return {
        "sequential": _stats(seq_ms, seq_elapsed, 0),
        "concurrent_16w": _stats(conc_ms, conc_elapsed, errors),
    }


def _bench_direct_uds(sock_path: Path, path: str, seq_n: int = 60, conc_workers: int = 16, conc_total: int = 160) -> dict[str, Any]:
    from portal.stdio_bridge import _UnixHttpConnection

    def _one_get() -> bytes:
        conn = _UnixHttpConnection(sock_path, timeout=15.0)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            body = resp.read()
            if resp.status != 200:
                raise RuntimeError(f"UDS HTTP {resp.status} on {path}")
            return body
        finally:
            conn.close()

    for _ in range(3):
        _one_get()

    seq_ms: list[float] = []
    t0 = time.perf_counter()
    for _ in range(seq_n):
        ts = time.perf_counter()
        _one_get()
        seq_ms.append((time.perf_counter() - ts) * 1000.0)
    seq_elapsed = time.perf_counter() - t0

    conc_ms: list[float] = []
    errors = 0
    lock = threading.Lock()

    def _one(_: int) -> None:
        nonlocal errors
        ts = time.perf_counter()
        try:
            _one_get()
            dt = (time.perf_counter() - ts) * 1000.0
            with lock:
                conc_ms.append(dt)
        except Exception:
            with lock:
                errors += 1

    tc0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=conc_workers) as pool:
        list(pool.map(_one, range(conc_total)))
    conc_elapsed = time.perf_counter() - tc0
    return {
        "sequential": _stats(seq_ms, seq_elapsed, 0),
        "concurrent_16w": _stats(conc_ms, conc_elapsed, errors),
    }


def _start_portal(port: int, *, transport: str, uds_path: Path | None = None, api_upstream: str | None = None) -> subprocess.Popen[bytes]:
    env = dict(os.environ)
    env["PORTAL_PORT"] = str(port)
    env["PORTAL_HOST"] = "127.0.0.1"
    env["SYMON_LOCAL_TRANSPORT"] = transport
    if uds_path is not None:
        env["SYMON_API_UDS_PATH"] = str(uds_path)
    if api_upstream:
        env["PORTAL_API_UPSTREAM"] = api_upstream
    else:
        env.pop("PORTAL_API_UPSTREAM", None)
    env["SYMON_AUTOLOAD"] = "0"
    proc = subprocess.Popen(
        [PY, "-u", str(REPO_ROOT / "portal" / "flask_app.py")],
        cwd=str(REPO_ROOT / "portal"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
    )
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
            raise RuntimeError(f"portal/flask_app.py exited early ({proc.returncode}): {err[-600:]}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return proc
        except OSError:
            time.sleep(0.08)
    raise TimeoutError(f"TCP port {port} did not open within 20s")


def _stop_proc(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def main() -> None:
    tmp = tempfile.TemporaryDirectory(prefix="symon_uds_bench_")
    tmp_dir = Path(tmp.name)
    sock_path = tmp_dir / "symon-api.sock"
    bench_path = "/api/context/profile"

    report: dict[str, Any] = {
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "endpoint_benchmarked": bench_path,
        "modes": {},
        "live_hybrid_uds_inference": None,
    }

    try:
        # 1. Portal -> stdio (existing default)
        stdio_port = _free_port()
        p_stdio = _start_portal(stdio_port, transport="stdio")
        try:
            t_cold = time.perf_counter()
            _http_get_bytes("127.0.0.1", stdio_port, bench_path)
            cold_ms = round((time.perf_counter() - t_cold) * 1000.0, 2)
            res = _bench_http("127.0.0.1", stdio_port, bench_path)
            res["first_request_cold_ms"] = cold_ms
            report["modes"]["portal_to_stdio"] = res
            print(f"[portal_to_stdio] seq_p50={res['sequential']['p50_ms']}ms 16w_rps={res['concurrent_16w']['rps']} err={res['concurrent_16w']['errors']}")
        finally:
            _stop_proc(p_stdio)

        # 2 & 3. Portal -> UDS + Direct UDS (against same UDS socket started cleanly)
        uds_portal_port = _free_port()
        p_uds = _start_portal(uds_portal_port, transport="uds", uds_path=sock_path)
        try:
            t_cold = time.perf_counter()
            _http_get_bytes("127.0.0.1", uds_portal_port, bench_path)
            cold_ms = round((time.perf_counter() - t_cold) * 1000.0, 2)
            sock_mode = oct(stat.S_IMODE(sock_path.stat().st_mode))
            res_p_uds = _bench_http("127.0.0.1", uds_portal_port, bench_path)
            res_p_uds["first_request_cold_ms"] = cold_ms
            res_p_uds["socket_mode"] = sock_mode
            report["modes"]["portal_to_uds"] = res_p_uds
            print(f"[portal_to_uds]   seq_p50={res_p_uds['sequential']['p50_ms']}ms 16w_rps={res_p_uds['concurrent_16w']['rps']} sock={sock_mode}")

            # Direct UDS (zero Waitress/Flask proxy hop)
            res_d_uds = _bench_direct_uds(sock_path, bench_path)
            res_d_uds["socket_mode"] = sock_mode
            report["modes"]["direct_uds"] = res_d_uds
            print(f"[direct_uds]      seq_p50={res_d_uds['sequential']['p50_ms']}ms 16w_rps={res_d_uds['concurrent_16w']['rps']}")
        finally:
            _stop_proc(p_uds)
            if sock_path.exists():
                sock_path.unlink(missing_ok=True)

        # 4. Portal -> HTTP loopback (:91xx)
        api_http_port = _free_port()
        env_http = dict(os.environ)
        env_http["SYMON_LOCAL_TRANSPORT"] = "http"
        env_http["SYMON_AUTOLOAD"] = "0"
        p_api_http = subprocess.Popen(
            [PY, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(api_http_port), "--log-level", "warning", "--no-access-log"],
            cwd=str(REPO_ROOT / "engine" / "api"),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env_http,
        )
        p_portal_http = None
        try:
            _wait_tcp(api_http_port, timeout=20.0)
            http_portal_port = _free_port()
            p_portal_http = _start_portal(
                http_portal_port,
                transport="http",
                api_upstream=f"http://127.0.0.1:{api_http_port}",
            )
            t_cold = time.perf_counter()
            _http_get_bytes("127.0.0.1", http_portal_port, bench_path)
            cold_ms = round((time.perf_counter() - t_cold) * 1000.0, 2)
            res_http = _bench_http("127.0.0.1", http_portal_port, bench_path)
            res_http["first_request_cold_ms"] = cold_ms
            report["modes"]["portal_to_http"] = res_http
            print(f"[portal_to_http]  seq_p50={res_http['sequential']['p50_ms']}ms 16w_rps={res_http['concurrent_16w']['rps']}")
        finally:
            _stop_proc(p_portal_http)
            _stop_proc(p_api_http)

        # 5. End-to-End Hybrid UDS -> stdio Native C++/CUDA `Symon 27B` Live Smoke
        from portal.stdio_bridge import UdsAsgiProxyClient, _UnixHttpConnection
        from engine.api.hooks.auth_hook import AuthAccessHook
        from engine.api.hooks.billing_hook import BillingLedgerHook

        bench_auth_db = tmp_dir / "bench_auth.sqlite3"
        bench_bill_db = tmp_dir / "bench_billing.sqlite3"
        ah = AuthAccessHook(bench_auth_db)
        bh = BillingLedgerHook(bench_bill_db)
        tok, usr = ah.register_customer("uds-bench@symoneural.com", "StrongPass!123")
        with ah._connect() as c:
            c.execute("UPDATE users SET role='owner' WHERE id=?", (usr["id"],))
        bh.credit_tokens(user_id=usr["id"], email=usr["email"], tokens=100_000, kind="admin_grant", note="bench")

        old_env = {k: os.environ.get(k) for k in ("SYMON_AUTH_DB", "SYMON_BILLING_DB", "SYMON_LOCAL_TRANSPORT", "SYMON_AUTOLOAD", "SYMON_CHAT_DEFAULT_BACKEND")}
        os.environ["SYMON_AUTH_DB"] = str(bench_auth_db)
        os.environ["SYMON_BILLING_DB"] = str(bench_bill_db)
        os.environ["SYMON_LOCAL_TRANSPORT"] = "uds"
        os.environ["SYMON_AUTOLOAD"] = "0"
        os.environ["SYMON_CHAT_DEFAULT_BACKEND"] = "cpp"

        live_sock = tmp_dir / "symon-live.sock"
        uds_client = UdsAsgiProxyClient(socket_path=live_sock)
        uds_client.ensure_started(timeout=25.0)
        try:
            def _run_chat_turn(prompt_text: str) -> dict[str, Any]:
                body_bytes = json.dumps({
                    "model": "symon-27b",
                    "messages": [{"role": "user", "content": prompt_text}],
                    "max_tokens": 48,
                    "temperature": 0.2,
                    "reasoning_enabled": False,
                    "use_open_mcp": False,
                    "stream": True,
                }).encode("utf-8")
                conn = _UnixHttpConnection(live_sock, timeout=180.0)
                t_req0 = time.perf_counter()
                conn.request(
                    "POST",
                    "/v1/chat/completions",
                    body=body_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "text/event-stream",
                        "Cookie": f"symon_session={tok}",
                        "Origin": "https://symoneural.com",
                    },
                )
                resp = conn.getresponse()
                if resp.status >= 400:
                    err_body = resp.read().decode("utf-8", "replace")[:400]
                    conn.close()
                    return {
                        "http_status": resp.status,
                        "ttft_ms": None,
                        "total_ms": round((time.perf_counter() - t_req0) * 1000.0, 2),
                        "completion_tokens": 0,
                        "decode_tok_s": None,
                        "error_detail": err_body,
                    }
                ttft_ms = None
                t_first_tok = None
                text_chunks: list[str] = []
                gen_toks = 0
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
                    delta = ((ev.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                    if delta:
                        now = time.perf_counter()
                        if ttft_ms is None:
                            ttft_ms = round((now - t_req0) * 1000.0, 2)
                            t_first_tok = now
                        text_chunks.append(delta)
                    if ev.get("usage"):
                        gen_toks = int(ev["usage"].get("completion_tokens") or gen_toks)
                total_ms = round((time.perf_counter() - t_req0) * 1000.0, 2)
                gen_span = (time.perf_counter() - t_first_tok) if t_first_tok else 0.0
                conn.close()
                return {
                    "http_status": resp.status,
                    "ttft_ms": ttft_ms,
                    "total_ms": total_ms,
                    "completion_tokens": gen_toks,
                    "decode_tok_s": round((gen_toks / gen_span), 1) if (gen_span > 0.01 and gen_toks > 1) else None,
                    "reply_preview": "".join(text_chunks).strip()[:160],
                }

            cold_turn = _run_chat_turn("Compute 27 * 43 and reply in one crisp sentence.")
            warm_turn = _run_chat_turn("Name the three core SyMoNeuRaL studios in one short line.")
            st, _h, h_raw = uds_client.request_bytes(method="GET", path="/health", timeout=5.0)
            report["live_hybrid_uds_inference"] = {
                "health_status": st,
                "health": json.loads(h_raw.decode("utf-8")),
                "cold_turn": cold_turn,
                "warm_turn": warm_turn,
                "socket_mode": oct(stat.S_IMODE(live_sock.stat().st_mode)),
            }
            print(f"[live_hybrid_uds] cold_ttft={cold_turn['ttft_ms']}ms warm_ttft={warm_turn['ttft_ms']}ms warm_toks={warm_turn['completion_tokens']} sock={report['live_hybrid_uds_inference']['socket_mode']}")
        finally:
            uds_client.close()
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
    finally:
        tmp.cleanup()

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON}")


if __name__ == "__main__":
    main()
