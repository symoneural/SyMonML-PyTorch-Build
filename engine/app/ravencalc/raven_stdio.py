#!/usr/bin/env python3
"""SyMoNeuRaL RavenCalc Beta — Unified Zero-HTTP Stdio & POSIX FIFO Engine.

Routes:
  - Fast deterministic quantitative ops (`kalshi_price`, `wilson_lb`, `pulse_qp`,
    `studio_vram`, `ping`) -> compiled native C++ binary `bin/raven-calc` over
    zero-HTTP `stdin`/`stdout` NDJSON pipes (<0.1 ms latency).
  - Exact symbolic calculus ops (`differentiate`, `integrate`, `limit`, `series`,
    `solve`, `simplify`, `evaluate`) -> `ravencalc.py` (`ravencalc/request/v1`).

Modes:
  1. `raven_stdio.py stdio`   — resident stdin/stdout NDJSON server (for KalshiLab,
     symon-pulse, symon-long-context-studio, symon-multi-model-workflow-studio)
  2. `raven_stdio.py daemon`  — listens on POSIX FIFO `/tmp/symon-pipes/raven-ctl.fifo`
     (reply FIFO `/tmp/symon-pipes/raven-ctl.reply`), zero HTTP/TCP ports
  3. `raven_stdio.py send '<json>'` — sends one request over `/tmp/symon-pipes/raven-ctl.fifo`
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

RC_DIR = Path(__file__).resolve().parent
CPP_BIN = RC_DIR / "bin" / "raven-calc"
PIPE_DIR = Path(os.environ.get("SYMON_PIPE_DIR", "/tmp/symon-pipes"))
CTL_FIFO = PIPE_DIR / "raven-ctl.fifo"
REPLY_FIFO = PIPE_DIR / "raven-ctl.reply"

CPP_OPS = {"ping", "kalshi_price", "wilson_lb", "pulse_qp", "studio_vram"}
SYMPY_OPS = {"differentiate", "integrate", "limit", "series", "solve", "simplify", "evaluate"}


def ensure_fifo(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not path.is_fifo():
        path.unlink()
    if not path.exists():
        os.mkfifo(path, 0o600)


class RavenCalcStdioEngine:
    """Thread-safe resident bridge over compiled C++ raven-calc + SymPy ravencalc.py."""

    def __init__(self, cpp_bin: Path = CPP_BIN) -> None:
        self.cpp_bin = cpp_bin
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._sympy_mod: Any | None = None

    def _ensure_cpp(self) -> subprocess.Popen[str]:
        if self._proc is None or self._proc.poll() is not None:
            if not self.cpp_bin.is_file():
                raise FileNotFoundError(
                    f"RavenCalc C++ binary missing at {self.cpp_bin}; run bash {RC_DIR / 'build_ravencalc.sh'}"
                )
            self._proc = subprocess.Popen(
                [str(self.cpp_bin)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        return self._proc

    def _load_sympy_mod(self) -> Any:
        if self._sympy_mod is not None:
            return self._sympy_mod
        if importlib.util.find_spec("sympy") is None:
            raise RuntimeError("sympy not installed in active Python environment")
        if str(RC_DIR) not in sys.path:
            sys.path.insert(0, str(RC_DIR))
        import ravencalc as rc_mod  # noqa: E402

        self._sympy_mod = rc_mod
        return rc_mod

    def execute(self, req: dict[str, Any]) -> dict[str, Any]:
        op = str(req.get("op") or req.get("operation") or "").strip()
        rid = str(req.get("id", "0"))
        if not op:
            return {"id": rid, "ok": False, "error": "missing op / operation"}

        if op in CPP_OPS:
            with self._lock:
                proc = self._ensure_cpp()
                assert proc.stdin is not None and proc.stdout is not None
                payload = dict(req)
                payload["id"] = rid
                payload["op"] = op
                proc.stdin.write(json.dumps(payload, separators=(",", ":")) + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError("raven-calc C++ subprocess closed stdout")
                return json.loads(line)

        if op in SYMPY_OPS:
            try:
                rc_mod = self._load_sympy_mod()
                s_req: dict[str, Any] = {
                    "schema": "ravencalc/request/v1",
                    "operation": op,
                    "expression": str(req.get("expression", "")),
                }
                if req.get("variable"):
                    s_req["variable"] = str(req["variable"])
                if req.get("point") is not None:
                    s_req["point"] = str(req["point"])
                if req.get("assume"):
                    s_req["assume"] = req["assume"]
                res = rc_mod.run_request(s_req)
                res["id"] = rid
                res["engine"] = "ravencalc-sympy-beta"
                return res
            except Exception as exc:
                return {"id": rid, "ok": False, "op": op, "error": str(exc)}

        if op == "capabilities":
            return {
                "id": rid,
                "ok": True,
                "engine": "ravencalc-beta",
                "transport": "stdio",
                "cpp_binary": str(self.cpp_bin),
                "cpp_ready": self.cpp_bin.is_file(),
                "sympy_ready": importlib.util.find_spec("sympy") is not None,
                "ctl_fifo": str(CTL_FIFO),
                "ops": sorted(CPP_OPS | SYMPY_OPS),
            }

        return {"id": rid, "ok": False, "error": f"unsupported op: {op}"}

    def close(self) -> None:
        with self._lock:
            if self._proc is None:
                return
            try:
                if self._proc.poll() is None and self._proc.stdin is not None:
                    self._proc.stdin.write('{"id":"close","op":"shutdown"}\n')
                    self._proc.stdin.flush()
                    self._proc.wait(timeout=2.0)
            except Exception:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
            finally:
                for s in (self._proc.stdin, self._proc.stdout):
                    if s is not None:
                        try:
                            s.close()
                        except Exception:
                            pass
                self._proc = None


def run_stdio_mode() -> None:
    eng = RavenCalcStdioEngine()
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                sys.stdout.write(json.dumps({"ok": False, "error": f"bad json: {exc}"}) + "\n")
                sys.stdout.flush()
                continue
            if str(req.get("op", "")).lower() == "shutdown":
                sys.stdout.write(json.dumps({"id": req.get("id", "0"), "ok": True, "op": "shutdown"}) + "\n")
                sys.stdout.flush()
                break
            resp = eng.execute(req)
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    finally:
        eng.close()


def run_daemon_mode() -> None:
    ensure_fifo(CTL_FIFO)
    ensure_fifo(REPLY_FIFO)
    eng = RavenCalcStdioEngine()
    stopping = False

    def _sig(_s: int, _f: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    ctl_fd = os.open(str(CTL_FIFO), os.O_RDWR | os.O_NONBLOCK)
    buf = ""
    print(f"[raven-calc] FIFO daemon listening on {CTL_FIFO} (reply: {REPLY_FIFO})", flush=True)
    try:
        while not stopping:
            rlist, _, _ = select.select([ctl_fd], [], [], 0.25)
            if not rlist:
                continue
            chunk = os.read(ctl_fd, 8192).decode("utf-8", errors="replace")
            if not chunk:
                continue
            buf += chunk
            while "\n" in buf:
                line, buf = buf.split("\n", 1)
                if not line.strip():
                    continue
                try:
                    req = json.loads(line)
                except json.JSONDecodeError as exc:
                    resp = {"ok": False, "error": f"bad json: {exc}"}
                    should_exit = False
                else:
                    if str(req.get("op", "")).lower() == "shutdown":
                        resp = {"id": req.get("id", "0"), "ok": True, "op": "shutdown"}
                        should_exit = True
                    else:
                        resp = eng.execute(req)
                        should_exit = False
                try:
                    rfd = os.open(str(REPLY_FIFO), os.O_WRONLY | os.O_NONBLOCK)
                    try:
                        os.write(rfd, (json.dumps(resp) + "\n").encode("utf-8"))
                    finally:
                        os.close(rfd)
                except OSError:
                    pass
                if should_exit:
                    stopping = True
                    break
    finally:
        eng.close()
        os.close(ctl_fd)


def send_fifo_request(raw_json: str, timeout: float = 15.0) -> dict[str, Any]:
    ensure_fifo(CTL_FIFO)
    ensure_fifo(REPLY_FIFO)
    req_obj = json.loads(raw_json)
    rfd = os.open(str(REPLY_FIFO), os.O_RDONLY | os.O_NONBLOCK)
    try:
        while True:
            try:
                if not os.read(rfd, 4096):
                    break
            except BlockingIOError:
                break
        with open(CTL_FIFO, "w", encoding="utf-8") as wfp:
            wfp.write(json.dumps(req_obj) + "\n")
            wfp.flush()
        deadline = time.perf_counter() + timeout
        buf = ""
        while time.perf_counter() < deadline:
            rlist, _, _ = select.select([rfd], [], [], 0.1)
            if not rlist:
                continue
            data = os.read(rfd, 16384).decode("utf-8", errors="replace")
            if data:
                buf += data
                if "\n" in buf:
                    return json.loads(buf.split("\n", 1)[0])
        raise TimeoutError("Timed out waiting for RavenCalc FIFO reply")
    finally:
        os.close(rfd)


def main() -> None:
    p = argparse.ArgumentParser(description="SyMoNeuRaL RavenCalc Beta zero-HTTP stdio / FIFO engine.")
    sub = p.add_subparsers(dest="mode", required=True)
    sub.add_parser("stdio", help="Run NDJSON stdin/stdout engine")
    sub.add_parser("daemon", help="Run POSIX FIFO daemon on /tmp/symon-pipes/raven-ctl.fifo")
    sp = sub.add_parser("send", help="Send one JSON request over /tmp/symon-pipes/raven-ctl.fifo")
    sp.add_argument("payload", help="JSON request string")
    args = p.parse_args()

    if args.mode == "stdio":
        run_stdio_mode()
    elif args.mode == "daemon":
        run_daemon_mode()
    elif args.mode == "send":
        print(json.dumps(send_fifo_request(args.payload), indent=2))


if __name__ == "__main__":
    main()
