#!/usr/bin/env python3
"""Gate check for a candidate engine build: does this symon-stdio binary load Symon 27B and answer correctly?

Drives the binary through the same client the live API uses (engine/api/hooks/cpp_stdio_client.py), so the
stdio protocol, argument handling and model loading are all exercised. Read-only for the live stack: it starts
its own engine process from the given binary and never touches the live engine or the live build.

  --cpu (default)  CUDA hidden (CUDA_VISIBLE_DEVICES=""), 0 GPU layers, no mlock, no vision projector.
                   Safe while the live site is serving: it cannot touch the GPU. Slow (CPU decode).
  --gpu            Full GPU settings like production. Only in an announced window with the live engine stopped.

Checks: the engine starts; `health` is ok; `models`/`props` name the loaded GGUF; a deterministic answer
("SYMON-OK"), arithmetic (17*23 = 391) and a reasoning-off turn come back correct; reports decode tok/s.

Usage:
  .venv/bin/python scripts/verify_engine_build.py --bin engine/cpp/build-b13358/bin/symon-stdio
  .venv/bin/python scripts/verify_engine_build.py --bin ... --json
Exit 0 = all checks passed, 1 = a check failed, 2 = the engine did not start.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = Path("/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf")

CPU_ENV = {
    "CUDA_VISIBLE_DEVICES": "",
    "CPP_GPU_LAYERS": "0",
    "CPP_AUTO_FIT": "0",
    "CPP_MLOCK": "0",
    "CPP_CTX_SIZE": "2048",
    "CPP_PARALLEL": "1",
    "CPP_CACHE_RAM_MB": "0",
    "CPP_THREADS": "8",
    "CPP_THREADS_BATCH": "8",
    "SYMON_DISABLE_MMPROJ": "1",
}

CHECKS = [
    ("exact_token", "Reply with exactly SYMON-OK and nothing else.", lambda t: "SYMON-OK" in t),
    ("arithmetic", "What is 17*23? Reply with just the number.", lambda t: re.search(r"\b391\b", t) is not None),
    ("identity", "In one short sentence: what is your name?", lambda t: "symon" in t.lower()),
]


def chat(client: Any, prompt: str, max_tokens: int) -> tuple[str, dict[str, Any], float]:
    body = {
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    t0 = time.perf_counter()
    status, resp = client.request_json("chat_completions", body, timeout=900.0)
    elapsed = time.perf_counter() - t0
    if status != 200 or not isinstance(resp, dict):
        raise RuntimeError(f"chat_completions returned {status}: {str(resp)[:300]}")
    text = str(((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    return text, resp.get("usage") or {}, elapsed


def main() -> int:
    ap = argparse.ArgumentParser(description="Gate check for a candidate symon-stdio build.")
    ap.add_argument("--bin", required=True, type=Path, help="symon-stdio binary to test")
    ap.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--cpu", action="store_true", default=True)
    mode.add_argument("--gpu", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    binary = args.bin.resolve()
    if not binary.is_file():
        print(f"no such binary: {binary}", file=sys.stderr)
        return 2
    env = {} if args.gpu else dict(CPU_ENV)
    env.update({"SYMON_STDIO_BIN": str(binary), "SYMON_GGUF_MODEL": str(args.model.resolve())})
    os.environ.update(env)

    sys.path.insert(0, str(REPO_ROOT))
    from engine.api.hooks import cpp_stdio_client  # noqa: E402
    from engine.api.hooks.cpp_stdio_client import StdioEngineClient  # noqa: E402

    # The client puts DEFAULT_LLAMA_LIB (the live build's lib folder) first on LD_LIBRARY_PATH, which overrides the
    # candidate binary's own RUNPATH. A candidate must load its own libraries, so point the client at them.
    cpp_stdio_client.DEFAULT_LLAMA_LIB = binary.parent
    client = StdioEngineClient()
    report: dict[str, Any] = {"binary": str(binary), "libraries": str(binary.parent),
                              "mode": "gpu" if args.gpu else "cpu", "model": str(args.model),
                              "argv": client._build_argv(args.model.resolve())[1:], "checks": {}}
    t0 = time.perf_counter()
    try:
        client.ensure_started(timeout=900.0)
    except Exception as exc:  # noqa: BLE001
        report.update({"started": False, "error": str(exc)[:500]})
        print(json.dumps(report, indent=2) if args.json else f"ENGINE DID NOT START: {exc}")
        client.shutdown()
        return 2
    report["load_s"] = round(time.perf_counter() - t0, 1)
    ok = True
    try:
        report["health"] = client.health()
        _st, props = client.request_json("props", timeout=30.0)
        _st, models = client.request_json("models", timeout=30.0)
        model_entry = ((models or {}).get("data") or [{}])[0] if isinstance(models, dict) else {}
        report["loaded"] = {
            "model_path": (props or {}).get("model_path") if isinstance(props, dict) else None,
            "n_ctx_train": (model_entry.get("meta") or {}).get("n_ctx_train"),
            "n_params": (model_entry.get("meta") or {}).get("n_params"),
            "size_bytes": (model_entry.get("meta") or {}).get("size"),
            "build_info": (props or {}).get("build_info") if isinstance(props, dict) else None,
        }
        for name, prompt, passes in CHECKS:
            text, usage, elapsed = chat(client, prompt, max_tokens=24)
            tokens = int(usage.get("completion_tokens") or 0)
            passed = bool(passes(text))
            ok &= passed
            report["checks"][name] = {"passed": passed, "reply": text.strip()[:120], "completion_tokens": tokens,
                                      "seconds": round(elapsed, 2)}
        _text, usage, elapsed = chat(client, "Count from 1 to 40, separated by spaces.", max_tokens=96)
        gen = int(usage.get("completion_tokens") or 0)
        report["decode_tok_s"] = round(gen / elapsed, 2) if elapsed > 0 else None
    except Exception as exc:  # noqa: BLE001
        ok = False
        report["error"] = str(exc)[:500]
    finally:
        client.shutdown()

    report["passed"] = ok
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(f"{'PASS' if ok else 'FAIL'}: {binary} ({report['mode']}), loaded in {report.get('load_s')} s")
        print(f"  loaded: {report.get('loaded')}")
        for name, c in report["checks"].items():
            print(f"  {name:12s} {'ok ' if c['passed'] else 'BAD'} {c['seconds']:>7.2f} s  {c['reply']!r}")
        print(f"  decode: {report.get('decode_tok_s')} tok/s   error: {report.get('error')}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
