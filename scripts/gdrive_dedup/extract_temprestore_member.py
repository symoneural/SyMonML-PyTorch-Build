#!/usr/bin/env python3
"""Early-exit zero-disk streaming extractor for targeted member(s) inside a huge remote .tar.gz."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DEFAULT_RCLONE_CONF, DEFAULT_REMOTE


def norm(p: str) -> str:
    p = p.replace("\\", "/").strip("/")
    while p.startswith("./"):
        p = p[2:]
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src-tar", required=True)
    ap.add_argument("--member-path", required=True)
    ap.add_argument("--dst", required=True)
    ap.add_argument("--expected-size", type=int, required=True)
    ap.add_argument("--remote", default=DEFAULT_REMOTE)
    ap.add_argument("--rclone-conf", type=Path, default=DEFAULT_RCLONE_CONF)
    args = ap.parse_args()

    t0 = time.time()
    target_norm = norm(args.member_path)
    src_spec = f"{args.remote.rstrip(':')}:{args.src_tar.lstrip('/')}"
    dst_spec = f"{args.remote.rstrip(':')}:{args.dst.lstrip('/')}"

    cat = subprocess.Popen(
        ["rclone", "cat", src_spec, f"--config={args.rclone_conf}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert cat.stdout is not None
    dec = subprocess.Popen(
        ["pigz", "-dc"],
        stdin=cat.stdout,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    cat.stdout.close()
    assert dec.stdout is not None

    found = False
    md5_hex = ""
    written = 0
    seen = 0
    with tarfile.open(fileobj=dec.stdout, mode="r|") as tf:
        for m in tf:
            seen += 1
            if seen % 5000 == 0:
                print(f"[stream] scanned {seen:,} entries in {time.time() - t0:.1f}s", flush=True)
            ep = norm(m.name)
            if ep == target_norm:
                print(f"[stream] FOUND at entry #{seen}: {ep} ({m.size} bytes) -> streaming to {dst_spec}", flush=True)
                if m.size != args.expected_size:
                    raise RuntimeError(f"Size mismatch: {m.size} != {args.expected_size}")
                src_f = tf.extractfile(m)
                if src_f is None:
                    raise RuntimeError("extractfile returned None")
                rcat = subprocess.Popen(
                    ["rclone", "rcat", dst_spec, f"--config={args.rclone_conf}"],
                    stdin=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                assert rcat.stdin is not None
                h = hashlib.md5()
                while True:
                    chunk = src_f.read(1024 * 1024)
                    if not chunk:
                        break
                    h.update(chunk)
                    rcat.stdin.write(chunk)
                    written += len(chunk)
                rcat.stdin.close()
                rcat_err = rcat.stderr.read().decode(errors="replace") if rcat.stderr else ""
                rc = rcat.wait()
                if rc != 0:
                    raise RuntimeError(f"rclone rcat failed ({rc}): {rcat_err}")
                md5_hex = h.hexdigest()
                found = True
                break

    # Early-exit upstream cat/pigz cleanly without reading remaining ~140 GB
    for proc in (dec, cat):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()

    if not found:
        raise RuntimeError(f"Member not found before stream end: {target_norm}")

    md5_out = subprocess.check_output(["rclone", "md5sum", dst_spec, f"--config={args.rclone_conf}"], text=True).strip()
    ls_out = subprocess.check_output(["rclone", "ls", dst_spec, f"--config={args.rclone_conf}"], text=True).strip()
    print(f"[verify] uploaded={written} md5={md5_hex}", flush=True)
    print(f"[verify] rclone md5sum: {md5_out}", flush=True)
    print(f"[verify] rclone ls:     {ls_out}", flush=True)
    if not md5_out.startswith(md5_hex):
        raise RuntimeError(f"Remote MD5 verification mismatch: {md5_out} vs {md5_hex}")
    print(f"[done] Extracted & verified in {time.time() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
