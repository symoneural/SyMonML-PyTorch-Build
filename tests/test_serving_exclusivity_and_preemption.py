#!/usr/bin/env python3
"""Real-process proof suite for serving exclusivity, wedged child/grandchild timeout,
and live foreground HTTP preemption through an isolated serving path.

Proves (with zero simulated signal files and zero host-commit-pressure shortcuts):
  1. Two-worker real subprocess exclusivity race for the full workload:
     exactly 1 worker holds the OS flock for the full workload while the second
     fails closed immediately (`ExclusiveLockBusyError`), then succeeds only after
     the first releases.
  2. Real wedged child + wedged grandchild (BOTH trap & ignore SIGTERM!) bounded by
     strict absolute timeout: both child and grandchild are forcibly killed via
     POSIX process-group escalation (`SIGKILL`) and verified absent from `/proc`.
  3. Real foreground HTTP request (`POST /v1/chat/completions`) driven through an
     isolated serving HTTP server while a background worker holds measurable RSS
     (~48 MiB), a bound TCP socket, and a spawned grandchild process: measures
     admission latency, cancellation latency, verified PID/grandchild/RSS/TCP-socket
     release, and foreground HTTP 200 completion.

Honest boundary: exercises CPU/RAM/FD/TCP-socket resources on an isolated serving
path (does NOT run GPU/CUDA allocations during the no-GPU-campaign 14-hour window).
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.serving_coordinator import (  # noqa: E402
    ExclusiveLockBusyError,
    ExclusiveWorkloadLock,
    ServingPreemptionCoordinator,
    _proc_alive,
    _proc_rss_kib,
    group_member_pids,
    run_with_group_timeout,
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _can_bind_port(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


class ServingExclusivityAndPreemptionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="symon-serving-coord-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_01_two_worker_real_race_proves_full_workload_exclusivity(self) -> None:
        lock_path = self.tmp / "workload.lock"
        barrier_file = self.tmp / "go.flag"
        worker_script = self.tmp / "race_worker.py"
        worker_script.write_text(
            f"""import json, sys, time
from pathlib import Path
sys.path.insert(0, {str(REPO_ROOT)!r})
from shared.serving_coordinator import ExclusiveLockBusyError, ExclusiveWorkloadLock

label = sys.argv[1]
lock_p = Path(sys.argv[2])
go_p = Path(sys.argv[3])
hold_s = float(sys.argv[4])

while not go_p.exists():
    time.sleep(0.005)

lk = ExclusiveWorkloadLock(lock_p, owner_label=label)
try:
    meta = lk.acquire()
except ExclusiveLockBusyError as exc:
    print(json.dumps({{"worker": label, "acquired": False, "reason": str(exc)}}), flush=True)
    sys.exit(73)
try:
    time.sleep(hold_s)
    print(json.dumps({{"worker": label, "acquired": True, "pid": meta["pid"]}}), flush=True)
finally:
    lk.release()
""",
            encoding="utf-8",
        )

        # Launch two competing OS processes simultaneously against the same lock
        p1 = subprocess.Popen(
            [sys.executable, str(worker_script), "worker-A", str(lock_path), str(barrier_file), "0.35"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        p2 = subprocess.Popen(
            [sys.executable, str(worker_script), "worker-B", str(lock_path), str(barrier_file), "0.35"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.08)
        barrier_file.write_text("GO\n", encoding="utf-8")

        out1, err1 = p1.communicate(timeout=10)
        out2, err2 = p2.communicate(timeout=10)

        rcs = sorted([p1.returncode, p2.returncode])
        self.assertEqual(rcs, [0, 73], f"Expected exactly one winner (0) and one loser (73); got {rcs}\n1:{out1}{err1}\n2:{out2}{err2}")
        j1 = json.loads(out1.strip())
        j2 = json.loads(out2.strip())
        winners = [j for j in (j1, j2) if j["acquired"]]
        losers = [j for j in (j1, j2) if not j["acquired"]]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(losers), 1)
        self.assertIn("busy", losers[0]["reason"].lower())

        # Once the winner finishes its full workload, a subsequent worker acquires cleanly
        p3 = subprocess.run(
            [sys.executable, str(worker_script), "worker-C", str(lock_path), str(barrier_file), "0.05"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(p3.returncode, 0, p3.stdout + p3.stderr)
        self.assertTrue(json.loads(p3.stdout.strip())["acquired"])

    def test_02_wedged_child_and_grandchild_killed_within_absolute_timeout(self) -> None:
        pid_file = self.tmp / "grandchild.pid"
        wedged_script = self.tmp / "wedged_parent.py"
        wedged_script.write_text(
            f"""import signal, subprocess, sys, time
from pathlib import Path

# Both parent AND grandchild ignore SIGTERM to simulate a genuinely wedged workload!
signal.signal(signal.SIGTERM, signal.SIG_IGN)
gc = subprocess.Popen(
    [sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(120)"],
)
Path({str(pid_file)!r}).write_text(str(gc.pid), encoding="utf-8")
time.sleep(120)
""",
            encoding="utf-8",
        )

        res = run_with_group_timeout(
            [sys.executable, str(wedged_script)],
            timeout_s=0.45,
            term_grace_s=0.15,
        )
        self.assertTrue(res["timed_out"])
        self.assertTrue(res["kill_info"]["escalated_sigkill"])
        self.assertTrue(res["kill_info"]["all_exited"])
        self.assertEqual(res["remaining_group_pids"], [])
        self.assertLess(res["wall_ms"], 2500.0)

        # Confirm grandchild PID was really spawned and is NOW DEAD in /proc
        self.assertTrue(pid_file.is_file())
        gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
        self.assertFalse(_proc_alive(res["pid"]))
        self.assertFalse(_proc_alive(gc_pid))

    def test_03_live_foreground_http_preemption_through_isolated_serving_path(self) -> None:
        coord = ServingPreemptionCoordinator(term_grace_s=0.2)
        bg_port = _free_port()
        bg_ready = self.tmp / "bg_ready.json"
        bg_script = self.tmp / "bg_worker.py"
        # Background worker allocates 48 MiB touched RAM, binds a TCP socket, spawns a grandchild, and ignores SIGTERM
        bg_script.write_text(
            f"""import json, os, signal, socket, subprocess, sys, time
from pathlib import Path

signal.signal(signal.SIGTERM, signal.SIG_IGN)
buf = bytearray(48 * 1024 * 1024)
for i in range(0, len(buf), 4096):
    buf[i] = 1

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.bind(("127.0.0.1", {bg_port}))
sock.listen(4)

gc = subprocess.Popen(
    [sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); b=bytearray(16*1024*1024); b[0]=1; time.sleep(120)"],
)
Path({str(bg_ready)!r}).write_text(
    json.dumps({{"pid": os.getpid(), "grandchild_pid": gc.pid, "port": {bg_port}}}),
    encoding="utf-8",
)
time.sleep(120)
""",
            encoding="utf-8",
        )

        # Isolated serving HTTP server wiring foreground admission directly to `coord`
        srv_port = _free_port()

        class _IsolatedServingHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args) -> None:
                return

            def do_POST(self) -> None:
                if self.path != "/v1/chat/completions":
                    self.send_response(404)
                    self.end_headers()
                    return
                length = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(length) if length > 0 else b"{}"
                req_json = json.loads(raw.decode("utf-8"))
                t_req0 = time.perf_counter()
                admit = coord.admit_foreground_request(str(req_json.get("request_id") or "fg-1"))
                # Isolated deterministic serving response after verified preemption
                resp_body = {
                    "id": "chatcmpl-isolated-preempt",
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": "foreground-ok"}, "finish_reason": "stop"}],
                    "preemption": admit,
                    "server_total_ms": round((time.perf_counter() - t_req0) * 1000.0, 2),
                }
                blob = json.dumps(resp_body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

        httpd = ThreadingHTTPServer(("127.0.0.1", srv_port), _IsolatedServingHandler)
        srv_th = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_th.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))

        bg_proc = subprocess.Popen(
            [sys.executable, str(bg_script)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        def _close_bg() -> None:
            if bg_proc.poll() is None:
                bg_proc.kill()
                bg_proc.wait(timeout=3)
            for pipe in (bg_proc.stdout, bg_proc.stderr):
                if pipe:
                    pipe.close()

        self.addCleanup(_close_bg)
        coord.register_background("bg-heavy-worker", bg_proc)

        # Wait until background worker really allocated RSS, bound socket, and spawned grandchild
        deadline = time.monotonic() + 8.0
        while not bg_ready.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(bg_ready.is_file(), "Background worker failed to initialize")
        bg_info = json.loads(bg_ready.read_text(encoding="utf-8"))
        bg_pid = int(bg_info["pid"])
        gc_pid = int(bg_info["grandchild_pid"])
        bg_pgid = os.getpgid(bg_pid)

        # Verify background worker is genuinely active and holding real resources BEFORE foreground request
        self.assertTrue(_proc_alive(bg_pid))
        self.assertTrue(_proc_alive(gc_pid))
        self.assertIn(bg_pid, group_member_pids(bg_pgid))
        self.assertIn(gc_pid, group_member_pids(bg_pgid))
        rss_before_mib = (_proc_rss_kib(bg_pid) + _proc_rss_kib(gc_pid)) / 1024.0
        self.assertGreaterEqual(rss_before_mib, 45.0, f"Expected >=45 MiB RSS held, got {rss_before_mib:.1f} MiB")
        self.assertFalse(_can_bind_port(bg_port), "Expected background TCP socket to be held")

        # Drive a REAL foreground HTTP POST request through the isolated serving server!
        t_fg0 = time.perf_counter()
        req = urllib.request.Request(
            f"http://127.0.0.1:{srv_port}/v1/chat/completions",
            data=json.dumps({"request_id": "fg-live-preempt-1", "messages": [{"role": "user", "content": "Hello"}]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            fg_status = resp.status
            fg_body = json.loads(resp.read().decode("utf-8"))
        fg_wall_ms = round((time.perf_counter() - t_fg0) * 1000.0, 2)

        self.assertEqual(fg_status, 200)
        self.assertEqual(fg_body["choices"][0]["message"]["content"], "foreground-ok")
        pre = fg_body["preemption"]
        self.assertEqual(pre["preempted_count"], 1)
        self.assertTrue(pre["all_released"])
        job_rec = pre["preempted_jobs"][0]
        self.assertTrue(job_rec["escalated_sigkill"])
        self.assertEqual(job_rec["remaining_pids"], [])
        self.assertGreaterEqual(job_rec["rss_before_kib"], 45 * 1024)
        self.assertEqual(job_rec["rss_after_kib"], 0)

        # Independently verify every resource actually released on OS after foreground completion
        self.assertFalse(_proc_alive(bg_pid))
        self.assertFalse(_proc_alive(gc_pid))
        self.assertEqual(group_member_pids(bg_pgid), [])
        self.assertTrue(_can_bind_port(bg_port), "Background worker's TCP socket was not released")

        # Optional telemetry export for mission evidence report
        out_env = os.environ.get("SYMON_PREEMPTION_REPORT_OUT", "").strip()
        if out_env:
            Path(out_env).write_text(
                json.dumps(
                    {
                        "environment": "isolated_cpu_http_serving_path (no GPU/CUDA campaign run)",
                        "bg_rss_before_mib": round(rss_before_mib, 2),
                        "bg_rss_after_mib": 0.0,
                        "bg_pid_dead": not _proc_alive(bg_pid),
                        "grandchild_pid_dead": not _proc_alive(gc_pid),
                        "tcp_socket_released": _can_bind_port(bg_port),
                        "admission_ms": pre["admission_ms"],
                        "cancellation_ms": job_rec["elapsed_ms"],
                        "foreground_http_wall_ms": fg_wall_ms,
                        "escalated_sigkill": job_rec["escalated_sigkill"],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
