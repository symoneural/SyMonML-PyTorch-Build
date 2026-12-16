#!/usr/bin/env python3
"""What model is the live server actually running? Read-only; changes nothing.

Answers from the running engine process itself, not from config or docs:

  1. Finds the running `symon-stdio` process (the llama.cpp engine the API starts on the first chat).
  2. Reads its command line: the model file and the runtime settings it was started with.
  3. Reads /proc/<pid>/maps: which .gguf file is mapped into the process, by path AND inode. Matching the inode
     against the file on disk proves the metadata below comes from the exact bytes that are loaded (a file
     replaced after loading shows up as "(deleted)" or a different inode, and is reported).
  4. Reads that file's GGUF header: name, organization, license, architecture, size, layers, trained context,
     quantization, tokenizer and chat-template fingerprint.
  5. Reports the process's GPU memory (nvidia-smi) and host memory.

If no engine is running, the model is on standby (it loads with the first chat message); the script says so and
shows which file would load, then exits 3.

Usage:
  .venv/bin/python scripts/inspect_live_model.py            # human-readable
  .venv/bin/python scripts/inspect_live_model.py --json     # machine-readable
  .venv/bin/python scripts/inspect_live_model.py --sha256   # also hash the loaded file (15 GB: ~1 minute)
Exit: 0 loaded and verified, 3 standby (nothing loaded), 1 loaded file differs from the file on disk.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

ENGINE_NAME = "symon-stdio"
DEFAULT_MODEL = Path("/home/google/.cache/symon-preview-models/Symon-27B-IQ4_XS.gguf")

# llama.cpp file_type ids (gguf `general.file_type`) for the quantizations this stack uses.
FILE_TYPES = {0: "F32", 1: "F16", 7: "Q8_0", 15: "Q4_K_M", 17: "Q5_K_M", 18: "Q6_K", 30: "IQ4_XS", 32: "BF16",
              38: "MXFP4"}
SETTING_FLAGS = ("--ctx-size", "--parallel", "--cache-type-k", "--cache-type-v", "--flash-attn", "--n-gpu-layers",
                 "--fit", "--fit-target", "--fit-ctx", "--cache-ram", "--threads", "--threads-batch", "--mmproj",
                 "--image-max-tokens")
SETTING_SWITCHES = ("--kv-unified", "--jinja", "--mlock", "--no-kv-offload", "--no-mmap")


# --- GGUF header reader (stdlib only) ---------------------------------------------------------------------------

_SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


def read_gguf_metadata(path: Path) -> dict[str, Any]:
    """All key/value metadata from a GGUF header. Arrays longer than 64 items are summarised, not loaded."""
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError(f"{path} is not a GGUF file")
        version, = struct.unpack("<I", f.read(4))
        n_tensors, n_kv = struct.unpack("<QQ", f.read(16))

        def string() -> str:
            n, = struct.unpack("<Q", f.read(8))
            return f.read(n).decode("utf-8", "replace")

        def value(vtype: int) -> Any:
            if vtype == 8:
                return string()
            if vtype in _SCALAR:
                fmt = _SCALAR[vtype]
                return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]
            if vtype == 9:
                item_type, = struct.unpack("<I", f.read(4))
                n, = struct.unpack("<Q", f.read(8))
                if n <= 64:
                    return [value(item_type) for _ in range(n)]
                if item_type == 8:
                    for _ in range(n):
                        string()
                else:
                    f.seek(n * struct.calcsize(_SCALAR[item_type]), 1)
                return f"<array of {n}>"
            raise ValueError(f"unknown GGUF value type {vtype}")

        meta: dict[str, Any] = {"gguf.version": version, "gguf.tensor_count": n_tensors}
        for _ in range(n_kv):
            key = string()
            vtype, = struct.unpack("<I", f.read(4))
            meta[key] = value(vtype)
    return meta


def summarize(meta: dict[str, Any]) -> dict[str, Any]:
    arch = meta.get("general.architecture", "")
    template = meta.get("tokenizer.chat_template")
    file_type = meta.get("general.file_type")
    base = {k.split(".", 3)[-1]: v for k, v in meta.items() if k.startswith("general.base_model.")}
    return {
        "name": meta.get("general.name"),
        "basename": meta.get("general.basename"),
        "organization": meta.get("general.organization"),
        "license": meta.get("general.license"),
        "base_model_in_file": base or "not recorded in the file",
        "architecture": arch,
        "size_label": meta.get("general.size_label"),
        "layers": meta.get(f"{arch}.block_count"),
        "trained_context": meta.get(f"{arch}.context_length"),
        "embedding_length": meta.get(f"{arch}.embedding_length"),
        "quantization": FILE_TYPES.get(file_type, f"file_type {file_type}"),
        "tokenizer": meta.get("tokenizer.ggml.model"),
        "chat_template_sha256_12": hashlib.sha256(template.encode()).hexdigest()[:12] if isinstance(template, str) else None,
        "tensor_count": meta.get("gguf.tensor_count"),
    }


# --- the running engine -----------------------------------------------------------------------------------------

def engine_pids() -> list[int]:
    pids = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv0 = (entry / "cmdline").read_bytes().split(b"\0", 1)[0].decode()
        except OSError:
            continue
        if Path(argv0).name == ENGINE_NAME:
            pids.append(int(entry.name))
    return sorted(pids)


def engine_args(pid: int) -> list[str]:
    return [a.decode() for a in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if a]


def settings_from_args(args: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for i, arg in enumerate(args):
        if arg in SETTING_FLAGS and i + 1 < len(args):
            out[arg.lstrip("-")] = args[i + 1]
        elif arg in SETTING_SWITCHES:
            out[arg.lstrip("-")] = True
    model = args[args.index("--model") + 1] if "--model" in args else None
    return {"model_arg": model, "settings": out}


def mapped_ggufs(pid: int) -> list[dict[str, Any]]:
    """Unique .gguf files mapped into the process: path, inode, and whether the file was replaced since."""
    seen: dict[tuple[str, int], dict[str, Any]] = {}
    for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
        parts = line.split(maxsplit=5)
        if len(parts) < 6 or ".gguf" not in parts[5]:
            continue
        start, end = (int(x, 16) for x in parts[0].split("-"))
        path, inode = parts[5], int(parts[4])
        rec = seen.setdefault((path, inode), {"path": path.replace(" (deleted)", ""), "inode": inode,
                                               "deleted": path.endswith("(deleted)"), "mapped_bytes": 0})
        rec["mapped_bytes"] += end - start
    return list(seen.values())


def gpu_memory_mib(pid: int) -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in out.splitlines():
        cells = [c.strip() for c in line.split(",")]
        if len(cells) == 2 and cells[0] == str(pid) and cells[1].isdigit():
            return int(cells[1])
    return None


def host_memory(pid: int) -> dict[str, str]:
    fields = {}
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        key, _, val = line.partition(":")
        if key in ("VmRSS", "VmLck"):
            fields[key] = val.strip()
    return fields


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(16 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect(want_sha: bool) -> tuple[int, dict[str, Any]]:
    pids = engine_pids()
    if not pids:
        configured = os.environ.get("SYMON_GGUF_MODEL", "").strip()
        would_load = Path(configured) if configured else DEFAULT_MODEL
        report: dict[str, Any] = {"state": "standby", "detail": "no symon-stdio process: the model loads with the next chat message",
                                  "would_load": str(would_load)}
        if would_load.is_file():
            report["would_load_metadata"] = summarize(read_gguf_metadata(would_load))
        return 3, report

    engines = []
    status = 0
    for pid in pids:
        args = engine_args(pid)
        info = settings_from_args(args)
        maps = mapped_ggufs(pid)
        loaded = []
        for m in maps:
            path = Path(m["path"])
            on_disk_inode = path.stat().st_ino if path.exists() else None
            same_bytes = (not m["deleted"]) and on_disk_inode == m["inode"]
            entry = {**m, "file_on_disk_is_the_loaded_one": same_bytes}
            if same_bytes:
                entry["metadata"] = summarize(read_gguf_metadata(path))
                if want_sha:
                    entry["sha256"] = sha256_file(path)
            else:
                status = 1
            loaded.append(entry)
        engines.append({"pid": pid, **info, "mapped_gguf_files": loaded, "gpu_memory_mib": gpu_memory_mib(pid),
                        "host_memory": host_memory(pid)})
    return status, {"state": "loaded", "engines": engines}


def print_human(report: dict[str, Any]) -> None:
    if report["state"] == "standby":
        print("STANDBY: no model is loaded right now (it loads with the next chat message).")
        print(f"  Would load: {report['would_load']}")
        for k, v in (report.get("would_load_metadata") or {}).items():
            print(f"    {k:26s} {v}")
        return
    for eng in report["engines"]:
        print(f"LOADED: symon-stdio pid {eng['pid']}")
        print(f"  Started with model: {eng['model_arg']}")
        for k, v in eng["settings"].items():
            print(f"    --{k:24s} {v}")
        print(f"  GPU memory: {eng['gpu_memory_mib']} MiB   host: {eng['host_memory']}")
        for m in eng["mapped_gguf_files"]:
            verdict = "same file as on disk (inode match)" if m["file_on_disk_is_the_loaded_one"] else \
                "DIFFERS from the file now on disk (replaced or deleted after loading)"
            print(f"  Mapped: {m['path']}  [{m['mapped_bytes'] / 2**30:.2f} GiB mapped, {verdict}]")
            for k, v in (m.get("metadata") or {}).items():
                print(f"    {k:26s} {v}")
            if m.get("sha256"):
                print(f"    {'sha256':26s} {m['sha256']}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Report the model the live server has loaded (read-only).")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--sha256", action="store_true", help="hash the loaded GGUF (slow)")
    args = ap.parse_args()
    status, report = inspect(args.sha256)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print_human(report)
    return status


if __name__ == "__main__":
    sys.exit(main())
