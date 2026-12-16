#!/usr/bin/env python3
"""Operational CLI for the isolated NVIDIA Dynamo single-node stack on SYMON.

Commands:
  status     Inspect pinned Dynamo source, built wheels, isolated venv, and 4-partition VRAM plan.
  smoke-gms  Execute a bounded 4 MiB real-hardware NVIDIA GMS CUDA VMM roundtrip proof on GPU 0.
  smoke-e2e  Launch an isolated NVIDIA Dynamo Rust Frontend + Symon LLM/Encoder/Diffusers workers
             on a temporary loopback port (file discovery + ZMQ event plane, zero etcd/NATS),
             verify /health, /v1/models, streaming /v1/chat/completions, /v1/embeddings, and
             /v1/images/generations, then tear down cleanly.
  serve      Run the local NVIDIA Dynamo Frontend + Symon workers on 127.0.0.1:<port> until Ctrl+C.

Never touches live production ports (8000, 9100, 9200), symon-api.sock, or symonstack.service.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.api.hooks.dynamo_hook import (  # noqa: E402
    dynamo_chat_completion_stream,
    dynamo_embeddings,
    dynamo_health,
    dynamo_images_generate,
    dynamo_models,
)
from engine.dynamo.vram_partitions import (  # noqa: E402
    build_symon_5070ti_plan,
    run_gms_cuda_vmm_roundtrip,
)

DEFAULT_BUILD_ROOT = Path(os.environ.get("DYNAMO_BUILD_ROOT", "/home/google/SymonBuilds/dynamo-build"))
DEFAULT_PIN_PATH = Path(os.environ.get("DYNAMO_PIN", "/home/google/nvidia-refs/_pins/dynamo.pin.json"))
DEFAULT_DEV_PORT = 18088


def _dynamo_python(build_root: Path = DEFAULT_BUILD_ROOT) -> Path:
    return build_root / ".venv" / "bin" / "python"


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_models(base_url: str, required_models: set[str], timeout: float = 30.0) -> list[str]:
    deadline = time.monotonic() + timeout
    last_ids: list[str] = []
    while time.monotonic() < deadline:
        resp = dynamo_models(base_url=base_url, timeout=1.5)
        ids = [str(item.get("id") or "") for item in (resp.get("data") or []) if isinstance(item, dict)]
        last_ids = ids
        if required_models.issubset(set(ids)):
            return sorted(ids)
        time.sleep(0.25)
    raise TimeoutError(
        f"Timed out waiting for Dynamo models {sorted(required_models)} at {base_url}; observed {last_ids}"
    )


def _terminate_all(procs: list[subprocess.Popen[str]]) -> None:
    for p in reversed(procs):
        if p.poll() is None:
            p.terminate()
    deadline = time.monotonic() + 5.0
    for p in reversed(procs):
        if p.poll() is None:
            rem = max(0.2, deadline - time.monotonic())
            try:
                p.wait(timeout=rem)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=2.0)


def cmd_status(args: argparse.Namespace) -> int:
    build_root = Path(args.build_root)
    pin_data = json.loads(DEFAULT_PIN_PATH.read_text(encoding="utf-8")) if DEFAULT_PIN_PATH.is_file() else {}
    wheels_dir = build_root / "wheels"
    wheels = sorted(p.name for p in wheels_dir.glob("*.whl")) if wheels_dir.is_dir() else []
    py = _dynamo_python(build_root)

    imports_ok: dict[str, bool] = {}
    if py.is_file():
        probe = subprocess.run(
            [
                str(py),
                "-c",
                (
                    "import importlib, json; "
                    "mods=['dynamo._core','dynamo.runtime','dynamo.llm','dynamo.frontend','gpu_memory_service']; "
                    "out={}; "
                    "\nfor m in mods:\n"
                    "  try:\n"
                    "    importlib.import_module(m); out[m]=True\n"
                    "  except Exception:\n"
                    "    out[m]=False\n"
                    "print(json.dumps(out))"
                ),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if probe.returncode == 0 and probe.stdout.strip():
            imports_ok = json.loads(probe.stdout.strip())

    report = {
        "pin": {
            "path": str(DEFAULT_PIN_PATH),
            "commit_sha": pin_data.get("commit_sha", ""),
            "declared_license": pin_data.get("declared_license", ""),
            "acquired": pin_data.get("acquired", ""),
        },
        "build_root": str(build_root),
        "venv_python": str(py),
        "venv_exists": py.is_file(),
        "wheels": wheels,
        "imports": imports_ok,
        "vram_plan": build_symon_5070ti_plan().to_dict(),
    }
    print(json.dumps(report, indent=2))
    return 0


def cmd_smoke_gms(args: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory(prefix="symon-gms-smoke-") as td:
        res = run_gms_cuda_vmm_roundtrip(
            runtime_dir=Path(td),
            alloc_mib=int(args.alloc_mib),
            device_index=int(args.device),
        )
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


def _launch_local_topology(
    *,
    py: Path,
    port: int,
    kv_dir: Path,
    llm_backend: str,
    diffusers_backend: str,
    include_encoder: bool = True,
    include_diffusers: bool = True,
    capture_logs: Path | None = None,
) -> list[subprocess.Popen[str]]:
    env = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT),
        "PYTHONDONTWRITEBYTECODE": "1",
        "DYN_DISCOVERY_BACKEND": "file",
        "DYN_FILE_KV": str(kv_dir),
        "DYN_REQUEST_PLANE": "tcp",
        "DYN_EVENT_PLANE": "zmq",
        "DYN_SYSTEM_PORT": "-1",
    }
    if llm_backend == "echo" and diffusers_backend == "synthetic":
        env["CUDA_VISIBLE_DEVICES"] = ""

    def _spawn(name: str, cmd: list[str]) -> subprocess.Popen[str]:
        if capture_logs is not None:
            capture_logs.mkdir(parents=True, exist_ok=True)
            with open(capture_logs / f"{name}.log", "w", encoding="utf-8") as log_fh:
                return subprocess.Popen(
                    cmd,
                    cwd=str(REPO_ROOT),
                    env=env,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
        return subprocess.Popen(cmd, cwd=str(REPO_ROOT), env=env, text=True)

    procs: list[subprocess.Popen[str]] = []
    procs.append(
        _spawn(
            "frontend",
            [
                str(py),
                "-m",
                "dynamo.frontend",
                "--http-host",
                "127.0.0.1",
                "--http-port",
                str(port),
                "--discovery-backend",
                "file",
                "--request-plane",
                "tcp",
                "--event-plane",
                "zmq",
            ],
        )
    )
    procs.append(
        _spawn(
            "llm_worker",
            [
                str(py),
                "-m",
                "engine.dynamo.symon_worker",
                "--model-name",
                "symon-27b",
                "--backend",
                llm_backend,
            ],
        )
    )
    if include_encoder:
        procs.append(
            _spawn(
                "encoder_worker",
                [
                    str(py),
                    "-m",
                    "engine.dynamo.encoder_worker",
                    "--model-name",
                    "symon-encoder-fp8",
                ],
            )
        )
    if include_diffusers:
        procs.append(
            _spawn(
                "diffusers_worker",
                [
                    str(py),
                    "-m",
                    "engine.dynamo.diffusers_worker",
                    "--model-name",
                    "symon-diffusers-fp8",
                    "--backend",
                    diffusers_backend,
                ],
            )
        )
    return procs


def run_smoke_e2e(
    *,
    build_root: Path = DEFAULT_BUILD_ROOT,
    timeout: float = 35.0,
) -> dict[str, Any]:
    """Run a complete isolated live E2E test against NVIDIA Dynamo's compiled Rust Frontend."""
    py = _dynamo_python(build_root)
    if not py.is_file():
        raise FileNotFoundError(f"Isolated Dynamo venv not found: {py} (run scripts/build_dynamo.sh first)")

    port = _free_loopback_port()
    base_url = f"http://127.0.0.1:{port}"
    t0 = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="symon-dynamo-e2e-") as td:
        td_path = Path(td)
        kv_dir = td_path / "file_kv"
        kv_dir.mkdir(parents=True, exist_ok=True)
        logs_dir = td_path / "logs"

        procs = _launch_local_topology(
            py=py,
            port=port,
            kv_dir=kv_dir,
            llm_backend="echo",
            diffusers_backend="synthetic",
            include_encoder=True,
            include_diffusers=True,
            capture_logs=logs_dir,
        )
        try:
            required = {"symon-27b", "symon-encoder-fp8", "symon-diffusers-fp8"}
            models = _wait_for_models(base_url, required, timeout=timeout)
            health = dynamo_health(base_url=base_url)

            # 1. Streaming Chat Completions through Rust Frontend -> Symon LLM worker
            chat_chunks: list[dict[str, Any]] = []
            assembled = []
            for raw_line in dynamo_chat_completion_stream(
                {
                    "model": "symon-27b",
                    "messages": [{"role": "user", "content": "Verify Symon Dynamo streaming"}],
                    "max_tokens": 64,
                },
                base_url=base_url,
                timeout=20.0,
            ):
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    continue
                obj = json.loads(data)
                chat_chunks.append(obj)
                choices = obj.get("choices") or []
                if choices:
                    piece = ((choices[0].get("delta") or {}).get("content")) or ""
                    if piece:
                        assembled.append(piece)
            chat_reply = "".join(assembled)

            # 2. Standalone Encoder /v1/embeddings
            emb_res = dynamo_embeddings(
                {"model": "symon-encoder-fp8", "input": "Blackwell sm_120 MXFP8"},
                base_url=base_url,
                timeout=20.0,
            )
            emb_vec = ((emb_res.get("data") or [{}])[0]).get("embedding")
            emb_dim = len(emb_vec) if isinstance(emb_vec, list) else 0

            # 3. Diffusers Decoder /v1/images/generations
            img_res = dynamo_images_generate(
                {"model": "symon-diffusers-fp8", "prompt": "SyMoNeuRaL geometric crest", "size": "64x64"},
                base_url=base_url,
                timeout=20.0,
            )
            b64_png = ((img_res.get("data") or [{}])[0]).get("b64_json") or ""
            png_bytes = base64.b64decode(b64_png) if b64_png else b""
            png_valid = png_bytes.startswith(b"\x89PNG\r\n\x1a\n")

            return {
                "ok": (
                    bool(health.get("up"))
                    and required.issubset(set(models))
                    and "Symon Dynamo worker active" in chat_reply
                    and emb_dim == 64
                    and png_valid
                ),
                "base_url": base_url,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "health": health,
                "models": models,
                "chat_stream": {
                    "chunks": len(chat_chunks),
                    "reply": chat_reply,
                },
                "embeddings": {
                    "dim": emb_dim,
                    "model": emb_res.get("model"),
                },
                "images": {
                    "png_valid": png_valid,
                    "png_bytes": len(png_bytes),
                    "size": img_res.get("size"),
                },
            }
        except Exception:
            for lf in sorted(logs_dir.glob("*.log")):
                sys.stderr.write(f"\n--- {lf.name} ---\n{lf.read_text(encoding='utf-8', errors='replace')[-2000:]}\n")
            raise
        finally:
            _terminate_all(procs)


def cmd_smoke_e2e(args: argparse.Namespace) -> int:
    res = run_smoke_e2e(build_root=Path(args.build_root), timeout=float(args.timeout))
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


def cmd_serve(args: argparse.Namespace) -> int:
    py = _dynamo_python(Path(args.build_root))
    if not py.is_file():
        sys.stderr.write(f"ERROR: isolated Dynamo venv missing at {py}; run scripts/build_dynamo.sh first.\n")
        return 1

    with tempfile.TemporaryDirectory(prefix="symon-dynamo-serve-") as td:
        kv_dir = Path(td) / "file_kv"
        kv_dir.mkdir(parents=True, exist_ok=True)
        procs = _launch_local_topology(
            py=py,
            port=int(args.port),
            kv_dir=kv_dir,
            llm_backend=args.llm_backend,
            diffusers_backend=args.diffusers_backend,
            include_encoder=not args.no_encoder,
            include_diffusers=not args.no_diffusers,
        )
        stop = False

        def _on_sig(_signum: int, _frame: Any) -> None:
            nonlocal stop
            stop = True

        signal.signal(signal.SIGINT, _on_sig)
        signal.signal(signal.SIGTERM, _on_sig)
        try:
            while not stop:
                for p in procs:
                    if p.poll() is not None:
                        return p.returncode or 1
                time.sleep(0.5)
        finally:
            _terminate_all(procs)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SymonStack NVIDIA Dynamo local orchestrator")
    parser.add_argument("--build-root", default=str(DEFAULT_BUILD_ROOT))
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Inspect Dynamo source pin, wheels, venv, and 4-partition VRAM plan")

    p_gms = sub.add_parser("smoke-gms", help="Run real-hardware NVIDIA GMS CUDA VMM roundtrip proof")
    p_gms.add_argument("--alloc-mib", type=int, default=4)
    p_gms.add_argument("--device", type=int, default=0)

    p_e2e = sub.add_parser("smoke-e2e", help="Boot isolated Rust Frontend + 3 Symon workers and verify OpenAI APIs")
    p_e2e.add_argument("--timeout", type=float, default=35.0)

    p_srv = sub.add_parser("serve", help="Run local single-node NVIDIA Dynamo stack on loopback")
    p_srv.add_argument("--port", type=int, default=DEFAULT_DEV_PORT)
    p_srv.add_argument("--llm-backend", choices=("echo", "stdio"), default="echo")
    p_srv.add_argument("--diffusers-backend", choices=("synthetic", "sigils"), default="synthetic")
    p_srv.add_argument("--no-encoder", action="store_true")
    p_srv.add_argument("--no-diffusers", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "smoke-gms":
        return cmd_smoke_gms(args)
    if args.cmd == "smoke-e2e":
        return cmd_smoke_e2e(args)
    if args.cmd == "serve":
        return cmd_serve(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
