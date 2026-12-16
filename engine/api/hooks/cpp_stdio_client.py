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

from shared.runtime_paths import default_llm_model, default_mmproj_model

STACK_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STDIO_BIN = STACK_ROOT / "engine" / "cpp" / "build" / "bin" / "symon-stdio"
DEFAULT_LLAMA_LIB = STACK_ROOT / "engine" / "cpp" / "build" / "bin"
DEFAULT_MODEL = default_llm_model()
DEFAULT_MMPROJ = default_mmproj_model()


DEFAULT_CPP_CTX_SIZE = 16384
DEFAULT_CPP_CACHE_RAM_MB = 4096
MAX_CPP_CACHE_RAM_MB = 32768
DEFAULT_CPP_PARALLEL = 2
DEFAULT_CPP_THREADS = 10
DEFAULT_CPP_THREADS_BATCH = 10
DEFAULT_CPP_FIT_TARGET_MIB = 384
MAX_CPP_FIT_TARGET_MIB = 8192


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


def _parse_bounded_int(env_key: str, default: int, *, min_val: int, max_val: int) -> int:
    raw = os.environ.get(env_key, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError as exc:
        raise StdioEngineError(f"Invalid integer for {env_key}: {raw!r} (silent fallback refused)") from exc
    if val < min_val or val > max_val:
        raise StdioEngineError(
            f"Out-of-bounds {env_key}={val} (allowed range {min_val}..{max_val}; silent fallback refused)"
        )
    return val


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

    def _resolve_model(self, *, strict: bool = False) -> Path | None:
        raw = os.environ.get("SYMON_GGUF_MODEL", "").strip()
        if raw:
            p = Path(raw)
            if p.is_file():
                return p
            if strict:
                raise StdioEngineError(f"Configured SYMON_GGUF_MODEL does not exist: {p} (silent fallback refused)")
            return None
        if os.environ.get("SYMON_MODELS_DIR", "").strip():
            cand = default_llm_model()
            return cand if cand.is_file() else None
        return DEFAULT_MODEL if DEFAULT_MODEL.is_file() else None

    def resolve_runtime_config(self, model_path: Path | None = None, *, strict: bool = True) -> dict[str, Any]:
        """Resolve and validate inference runtime parameters without silent fallbacks."""
        raw_ngl = os.environ.get("CPP_GPU_LAYERS", "").strip().lower()
        if raw_ngl in ("", "auto"):
            ngl = 999
        else:
            ngl = _parse_bounded_int("CPP_GPU_LAYERS", 999, min_val=0, max_val=9999)
        auto_fit_raw = os.environ.get("CPP_AUTO_FIT", "1").strip().lower()
        if auto_fit_raw not in ("0", "1", "true", "false", "on", "off", "yes", "no"):
            raise StdioEngineError(f"Invalid CPP_AUTO_FIT={auto_fit_raw!r} (expected 0|1|on|off)")
        auto_fit_enabled = auto_fit_raw in ("1", "true", "on", "yes")
        # Treat unset / 'auto' / >=999 ("all layers that fit") as dynamic VRAM fit so
        # desktop NORMAL mode (~1 GiB VRAM used by Xorg/KDE) never OOM-crashes symon-stdio,
        # while COMPUTE mode automatically offloads 100% of layers onto CUDA.
        use_auto_fit = auto_fit_enabled and (raw_ngl in ("", "auto") or ngl >= 999)
        fit_target_mib = _parse_bounded_int(
            "CPP_FIT_TARGET_MIB",
            DEFAULT_CPP_FIT_TARGET_MIB,
            min_val=64,
            max_val=MAX_CPP_FIT_TARGET_MIB,
        )
        ctx = _parse_bounded_int("CPP_CTX_SIZE", DEFAULT_CPP_CTX_SIZE, min_val=512, max_val=262144)
        cache_ram = _parse_bounded_int("CPP_CACHE_RAM_MB", DEFAULT_CPP_CACHE_RAM_MB, min_val=0, max_val=MAX_CPP_CACHE_RAM_MB)
        parallel = _parse_bounded_int("CPP_PARALLEL", DEFAULT_CPP_PARALLEL, min_val=1, max_val=16)
        threads = _parse_bounded_int("CPP_THREADS", DEFAULT_CPP_THREADS, min_val=1, max_val=128)
        threads_batch = _parse_bounded_int("CPP_THREADS_BATCH", DEFAULT_CPP_THREADS_BATCH, min_val=1, max_val=128)
        no_kv_offload = os.environ.get("CPP_NO_KV_OFFLOAD", "0").strip().lower() in ("1", "true", "on", "yes")
        kv_k = os.environ.get("CPP_CACHE_TYPE_K", "q8_0").strip() or "q8_0"
        kv_v = os.environ.get("CPP_CACHE_TYPE_V", "q8_0").strip() or "q8_0"
        flash_attn = os.environ.get("CPP_FLASH_ATTN", "on").strip().lower() or "on"
        if flash_attn not in ("on", "off", "auto"):
            raise StdioEngineError(f"Invalid CPP_FLASH_ATTN={flash_attn!r} (expected on|off|auto)")
        allowed_kv = {"f16", "bf16", "f32", "q8_0", "q4_0", "q4_1", "iq4_nl", "q5_0", "q5_1"}
        if kv_k not in allowed_kv or kv_v not in allowed_kv:
            raise StdioEngineError(f"Invalid KV cache type K={kv_k!r}, V={kv_v!r}")

        disable_mmproj = os.environ.get("SYMON_DISABLE_MMPROJ", "0").strip() == "1"
        mmproj_raw = os.environ.get("SYMON_MMPROJ_GGUF", "").strip()
        mmproj_path: Path | None = None
        if not disable_mmproj:
            if mmproj_raw:
                cand = Path(mmproj_raw)
                if cand.is_file():
                    mmproj_path = cand
                elif strict:
                    raise StdioEngineError(f"Configured SYMON_MMPROJ_GGUF does not exist: {cand} (silent vision drop refused)")
            elif DEFAULT_MMPROJ.is_file():
                mmproj_path = DEFAULT_MMPROJ

        img_max_tokens = _parse_bounded_int("SYMON_IMAGE_MAX_TOKENS", 1024, min_val=64, max_val=8192)
        slot_n_ctx = max(512, ctx // parallel)
        fit_ctx = min(ctx, 8192)
        return {
            "model_path": str(model_path) if model_path is not None else "",
            "n_gpu_layers": ngl,
            "auto_fit": use_auto_fit,
            "fit_target_mib": fit_target_mib,
            "fit_ctx": fit_ctx,
            "no_kv_offload": no_kv_offload or ngl == 0,
            "total_n_ctx": ctx,
            "parallel_slots": parallel,
            "slot_n_ctx": slot_n_ctx,
            "kv_unified": True,
            "cache_ram_mb": cache_ram,
            "threads": threads,
            "threads_batch": threads_batch,
            "cache_type_k": kv_k,
            "cache_type_v": kv_v,
            "flash_attn": flash_attn,
            "has_mtmd": mmproj_path is not None,
            "mmproj_path": str(mmproj_path) if mmproj_path is not None else None,
            "image_max_tokens": img_max_tokens,
        }

    def _build_argv(self, model_path: Path) -> list[str]:
        cfg = self.resolve_runtime_config(model_path, strict=True)
        argv = [
            str(self.bin_path),
            "--model", str(model_path),
            "--ctx-size", str(cfg["total_n_ctx"]),
            "--cache-ram", str(cfg["cache_ram_mb"]),
            "--cache-type-k", str(cfg["cache_type_k"]),
            "--cache-type-v", str(cfg["cache_type_v"]),
            "--flash-attn", str(cfg["flash_attn"]),
            "--parallel", str(cfg["parallel_slots"]),
            "--threads", str(cfg["threads"]),
            "--threads-batch", str(cfg["threads_batch"]),
            "--kv-unified",
            "--jinja",
        ]
        if cfg["auto_fit"]:
            argv.extend([
                "--fit", "on",
                "--fit-target", str(cfg["fit_target_mib"]),
                "--fit-ctx", str(cfg["fit_ctx"]),
            ])
        else:
            argv.extend(["--fit", "off", "--n-gpu-layers", str(cfg["n_gpu_layers"])])
        if cfg["no_kv_offload"]:
            argv.append("--no-kv-offload")
        if _should_mlock():
            argv.extend(["--load-mode", "mmap+mlock"])
        if cfg["mmproj_path"]:
            argv.extend([
                "--mmproj", str(cfg["mmproj_path"]),
                "--no-mmproj-offload",
                "--image-max-tokens", str(cfg["image_max_tokens"]),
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
            model_path = self._resolve_model(strict=True)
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
                start_new_session=True,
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
                pgid: int | None = None
                try:
                    pgid = os.getpgid(proc.pid)
                except OSError:
                    pgid = None
                try:
                    if proc.stdin is not None:
                        proc.stdin.write(json.dumps({"id": "shutdown", "op": "shutdown"}) + "\n")
                        proc.stdin.flush()
                    proc.wait(timeout=8.0)
                except Exception:
                    try:
                        if pgid is not None:
                            os.killpg(pgid, 15)
                        else:
                            proc.terminate()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=4.0)
                    except Exception:
                        try:
                            if pgid is not None:
                                os.killpg(pgid, 9)
                            else:
                                proc.kill()
                        except OSError:
                            pass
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
            # Warm standby (avoid blocking /health with multi-second cold GPU load until requested)
            try:
                cfg = self.resolve_runtime_config(model_path, strict=False)
            except StdioEngineError as exc:
                return {"up": False, "transport": "stdio", "detail": str(exc)}
            return {
                "up": True,
                "transport": "stdio",
                "standby": True,
                "model_path": str(model_path),
                "has_mtmd": bool(cfg["has_mtmd"]),
                "total_n_ctx": int(cfg["total_n_ctx"]),
                "parallel_slots": int(cfg["parallel_slots"]),
                "slot_n_ctx": int(cfg["slot_n_ctx"]),
                "cache_ram_mb": int(cfg["cache_ram_mb"]),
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
            mid = "symon-27b" if model_path.name == DEFAULT_MODEL.name else model_path.stem.lower()
            return {"data": [{"id": mid, "model_path": str(model_path), "transport": "stdio"}]}
        try:
            _st, body = self.request_json("models", timeout=2.0)
            return body if isinstance(body, dict) else {"data": []}
        except Exception:
            return {"data": []}


_SINGLETON = StdioEngineClient()


def get_stdio_engine() -> StdioEngineClient:
    return _SINGLETON
