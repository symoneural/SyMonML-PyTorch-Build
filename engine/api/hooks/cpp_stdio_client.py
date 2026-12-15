"""Persistent thread-safe NDJSON stdio client for native C++ `symon-stdio` engine."""
from __future__ import annotations

import json
import os
import queue
import resource
import subprocess
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STDIO_BIN = STACK_ROOT / "engine" / "cpp" / "build" / "bin" / "symon-stdio"
DEFAULT_LLAMA_LIB = STACK_ROOT / "engine" / "cpp" / "build" / "bin"
DEFAULT_MODEL = Path("/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf")
DEFAULT_MMPROJ = Path("/home/google/.cache/symon-preview-models/mmproj-BF16.gguf")


def _should_mlock(mode: str | None = None) -> bool:
    """Return True when host DDR4 tensor pinning (`mmap+mlock`) is enabled and permitted."""
    raw = (os.environ.get("CPP_MLOCK", "auto") if mode is None else mode).strip().lower()
    if raw in ("0", "false", "no", "off", "never"):
        return False
    if raw in ("1", "true", "yes", "on", "always"):
        return True
    try:
        soft, _hard = resource.getrlimit(resource.RLIMIT_MEMLOCK)
    except Exception:
        return False
    return soft == resource.RLIM_INFINITY or soft >= 2 * 1024 * 1024 * 1024


class StdioEngineError(RuntimeError):
    pass


class StdioEngineClient:
    """Manages a persistent `symon-stdio` C++ process with multiplexed stdout streaming."""

    def __init__(self, bin_path: Path | None = None) -> None:
        self.bin_path = Path(os.environ.get("SYMON_STDIO_BIN") or bin_path or DEFAULT_STDIO_BIN)
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._reader_th: threading.Thread | None = None
        self._pending: dict[str, queue.Queue[dict[str, Any] | None]] = {}
        self._ready_info: dict[str, Any] = {}
        self._last_err: str = ""
        self._started_at: float | None = None

    def _resolve_model(self) -> Path | None:
        raw = os.environ.get("SYMON_GGUF_MODEL", "").strip()
        if raw:
            p = Path(raw)
            return p if p.is_file() else None
        return DEFAULT_MODEL if DEFAULT_MODEL.is_file() else None

    def _build_argv(self, model_path: Path) -> list[str]:
        ngl = os.environ.get("CPP_GPU_LAYERS", "999").strip() or "999"
        ctx = os.environ.get("CPP_CTX_SIZE", "10240").strip() or "10240"
        cache_ram = os.environ.get("CPP_CACHE_RAM_MB", "16384").strip() or "16384"
        parallel = os.environ.get("CPP_PARALLEL", "2").strip() or "2"
        threads = os.environ.get("CPP_THREADS", "12").strip() or "12"
        threads_batch = os.environ.get("CPP_THREADS_BATCH", "16").strip() or "16"
        kv_k = os.environ.get("CPP_CACHE_TYPE_K", "q8_0").strip() or "q8_0"
        kv_v = os.environ.get("CPP_CACHE_TYPE_V", "q8_0").strip() or "q8_0"
        flash_attn = os.environ.get("CPP_FLASH_ATTN", "on").strip() or "on"

        argv = [
            str(self.bin_path),
            "--model", str(model_path),
            "--ctx-size", str(ctx),
            "--n-gpu-layers", str(ngl),
            "--cache-ram", str(cache_ram),
            "--cache-type-k", str(kv_k),
            "--cache-type-v", str(kv_v),
            "--flash-attn", str(flash_attn),
            "--parallel", str(parallel),
            "--threads", str(threads),
            "--threads-batch", str(threads_batch),
            "--kv-unified",
            "--jinja",
        ]
        if ngl == "0":
            argv.append("--no-kv-offload")
        if _should_mlock():
            argv.extend(["--load-mode", "mmap+mlock"])
        mmproj_raw = os.environ.get("SYMON_MMPROJ_GGUF", "").strip()
        mmproj_p = Path(mmproj_raw) if mmproj_raw else DEFAULT_MMPROJ
        if os.environ.get("SYMON_DISABLE_MMPROJ", "0") != "1" and mmproj_p.is_file():
            argv.extend([
                "--mmproj", str(mmproj_p),
                "--no-mmproj-offload",
                "--image-max-tokens", os.environ.get("SYMON_IMAGE_MAX_TOKENS", "1024"),
            ])
        return argv

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def ensure_started(self, timeout: float = 90.0) -> dict[str, Any]:
        with self._lock:
            if self.is_running() and self._ready_info:
                return dict(self._ready_info)
            if not self.bin_path.is_file():
                raise StdioEngineError(f"symon-stdio binary missing: {self.bin_path}")
            model_path = self._resolve_model()
            if model_path is None:
                raise StdioEngineError("No active GGUF model configured or present on disk.")

            self.shutdown()
            env = dict(os.environ)
            old_ld = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = f"{DEFAULT_LLAMA_LIB}:{old_ld}" if old_ld else str(DEFAULT_LLAMA_LIB)
            if os.environ.get("CPP_GPU_LAYERS", "999").strip() == "0":
                env["CUDA_VISIBLE_DEVICES"] = ""

            argv = self._build_argv(model_path)
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
            )
            assert proc.stdout is not None and proc.stdin is not None
            self._proc = proc
            self._ready_info = {}
            self._last_err = ""

            # Block briefly for the single JSON "ready" line on stdout
            ready_q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=1)

            def _reader() -> None:
                try:
                    for raw in proc.stdout:  # type: ignore[union-attr]
                        line = raw.strip()
                        if not line:
                            continue
                        try:
                            msg = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not self._ready_info and msg.get("event") in ("ready", "error"):
                            try:
                                ready_q.put_nowait(msg)
                            except queue.Full:
                                pass
                            continue
                        req_id = str(msg.get("id") or "")
                        q = self._pending.get(req_id)
                        if q is not None:
                            q.put(msg)
                finally:
                    try:
                        ready_q.put_nowait(None)
                    except queue.Full:
                        pass
                    for q in list(self._pending.values()):
                        q.put(None)

            self._reader_th = threading.Thread(target=_reader, name="symon-stdio-reader", daemon=True)
            self._reader_th.start()

            def _stderr_drain() -> None:
                if proc.stderr is None:
                    return
                tail: list[str] = []
                for line in proc.stderr:
                    tail.append(line.rstrip())
                    if len(tail) > 40:
                        tail.pop(0)
                    self._last_err = "\n".join(tail)

            threading.Thread(target=_stderr_drain, name="symon-stdio-stderr", daemon=True).start()

            try:
                first = ready_q.get(timeout=timeout)
            except queue.Empty as exc:
                self.shutdown()
                raise StdioEngineError("Timed out waiting for symon-stdio ready handshake.") from exc

            if first is None or first.get("event") != "ready":
                err_msg = (first or {}).get("error") or self._last_err[-400:] or "symon-stdio failed to start"
                self.shutdown()
                raise StdioEngineError(str(err_msg))

            self._ready_info = dict(first)
            self._started_at = time.time()
            return dict(self._ready_info)

    def shutdown(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._ready_info = {}
            if proc is None:
                return
            if proc.poll() is None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.write(json.dumps({"id": "shutdown", "op": "shutdown"}) + "\n")
                        proc.stdin.flush()
                    proc.wait(timeout=8.0)
                except Exception:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4.0)
                    except Exception:
                        proc.kill()
                        proc.wait(timeout=3.0)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if pipe:
                        pipe.close()
                except Exception:
                    pass

    def _send(self, payload: dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        line = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            self._proc.stdin.write(line)
            self._proc.stdin.flush()

    def request_json(self, op: str, body: dict[str, Any] | None = None, timeout: float = 180.0) -> tuple[int, Any]:
        self.ensure_started()
        req_id = uuid.uuid4().hex[:12]
        q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._pending[req_id] = q
        try:
            self._send({"id": req_id, "op": op, "body": body or {}})
            msg = q.get(timeout=timeout)
            if msg is None:
                raise StdioEngineError(self._last_err[-400:] or "symon-stdio pipe closed")
            if msg.get("event") == "error":
                raise StdioEngineError(str(msg.get("error") or "symon-stdio error"))
            return int(msg.get("status") or 200), msg.get("body")
        finally:
            self._pending.pop(req_id, None)

    def stream_sse(self, op: str, body: dict[str, Any], timeout: float = 180.0) -> Iterator[bytes]:
        self.ensure_started()
        req_id = uuid.uuid4().hex[:12]
        q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._pending[req_id] = q
        try:
            self._send({"id": req_id, "op": op, "body": body})
            while True:
                msg = q.get(timeout=timeout)
                if msg is None:
                    raise StdioEngineError(self._last_err[-400:] or "symon-stdio stream aborted")
                ev = msg.get("event")
                if ev == "chunk":
                    yield str(msg.get("chunk") or "").encode("utf-8")
                elif ev == "result":
                    yield f"data: {json.dumps(msg.get('body'))}\n\ndata: [DONE]\n\n".encode("utf-8")
                    break
                elif ev == "done":
                    break
                elif ev == "error":
                    raise StdioEngineError(str(msg.get("error") or "symon-stdio stream error"))
        finally:
            self._pending.pop(req_id, None)

    def health(self) -> dict[str, Any]:
        model_path = self._resolve_model()
        if not self.bin_path.is_file():
            return {"up": False, "transport": "stdio", "detail": "symon-stdio binary not built"}
        if model_path is None:
            return {"up": False, "transport": "stdio", "detail": "model paused or absent"}
        if not self.is_running():
            # Warm standby (avoid blocking /health with multi-second cold GPU load until requested or explicit health probe)
            return {
                "up": True,
                "transport": "stdio",
                "standby": True,
                "model_path": str(model_path),
                "has_mtmd": DEFAULT_MMPROJ.is_file(),
            }
        try:
            status, body = self.request_json("health", timeout=2.0)
            return {"up": status == 200, "transport": "stdio", **(body if isinstance(body, dict) else {})}
        except Exception as exc:
            return {"up": False, "transport": "stdio", "detail": str(exc)}

    def models(self) -> dict[str, Any]:
        model_path = self._resolve_model()
        if model_path is None:
            return {"data": []}
        if not self.is_running():
            return {"data": [{"id": "symon-27b", "model_path": str(model_path), "transport": "stdio"}]}
        try:
            _st, body = self.request_json("models", timeout=2.0)
            return body if isinstance(body, dict) else {"data": []}
        except Exception:
            return {"data": []}


_SINGLETON = StdioEngineClient()


def get_stdio_engine() -> StdioEngineClient:
    return _SINGLETON
