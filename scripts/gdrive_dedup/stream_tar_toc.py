#!/usr/bin/env python3
"""Zero-disk streaming Table-of-Contents analyzer for huge remote .tar.* archives.

Streams `rclone cat <remote>:<rel_path>` -> `pigz -dc` (or `zstd`/`xz`/`bzip2`) -> Python
sequential `tarfile` reader (`mode="r|"`) directly into an isolated SQLite DB + Markdown TOC
summary, writing ZERO extracted archive payload bytes to local NVMe disk.
"""

from __future__ import annotations

import argparse
import sqlite3
import subprocess
import sys
import tarfile
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DEFAULT_RCLONE_CONF, DEFAULT_REMOTE, classify_archive, fmt_bytes


def norm_path(raw: str) -> str:
    p = raw.replace("\\", "/").strip("/")
    while p.startswith("./"):
        p = p[2:]
    return p


def bucket_at(path: str, depth: int) -> str:
    parts = [x for x in path.split("/") if x]
    if not parts:
        return "(root)"
    return "/".join(parts[:depth])


def main() -> int:
    ap = argparse.ArgumentParser(description="Stream-index a huge remote tarball without touching NVMe.")
    ap.add_argument("--rel-path", required=True, help="Remote path, e.g. REVIEWNOW/symon-old-temprestore.tar.gz")
    ap.add_argument("--out-db", type=Path, required=True)
    ap.add_argument("--out-md", type=Path, required=True)
    ap.add_argument("--remote", default=DEFAULT_REMOTE)
    ap.add_argument("--rclone-conf", type=Path, default=DEFAULT_RCLONE_CONF)
    ap.add_argument("--max-entries", type=int, default=0, help="Optional cap for quick sampling")
    args = ap.parse_args()

    t0 = time.time()
    args.out_db.parent.mkdir(parents=True, exist_ok=True)
    if args.out_db.exists():
        args.out_db.unlink()

    conn = sqlite3.connect(args.out_db)
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.executescript(
        """
        CREATE TABLE tar_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_path TEXT NOT NULL,
            entry_name TEXT NOT NULL,
            bucket2 TEXT NOT NULL,
            bucket4 TEXT NOT NULL,
            bucket6 TEXT NOT NULL,
            size INTEGER NOT NULL,
            mtime INTEGER NOT NULL,
            archive_type TEXT,
            is_dir INTEGER NOT NULL DEFAULT 0
        );
        """
    )

    _, atype = classify_archive(Path(args.rel_path).name)
    decompressor = None
    if atype == "tar.gz":
        decompressor = ["pigz", "-dc"]
    elif atype == "tar.bz2":
        decompressor = ["bzip2", "-dc"]
    elif atype == "tar.xz":
        decompressor = ["xz", "-dc"]
    elif atype == "tar.zst":
        decompressor = ["zstd", "-dc"]

    cat_proc = subprocess.Popen(
        ["rclone", "cat", f"{args.remote.rstrip(':')}:{args.rel_path.lstrip('/')}", f"--config={args.rclone_conf}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert cat_proc.stdout is not None

    if decompressor:
        dec_proc = subprocess.Popen(
            decompressor,
            stdin=cat_proc.stdout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        cat_proc.stdout.close()
        stream = dec_proc.stdout
    else:
        dec_proc = None
        stream = cat_proc.stdout

    assert stream is not None

    batch: list[tuple[str, str, str, str, str, int, int, str | None, int]] = []
    b4_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    b6_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    nested_arch: list[tuple[int, str, str]] = []
    total_entries = 0
    total_files = 0
    total_uncomp = 0
    err_msg = ""

    try:
        with tarfile.open(fileobj=stream, mode="r|") as tf:
            for member in tf:
                ep = norm_path(member.name)
                if not ep:
                    continue
                is_dir = 1 if member.isdir() else 0
                sz = int(member.size or 0)
                mt = int(member.mtime or 0)
                ename = ep.rsplit("/", 1)[-1]
                b2 = bucket_at(ep, 2)
                b4 = bucket_at(ep, 4)
                b6 = bucket_at(ep, 6)
                _, ntype = classify_archive(ename) if not is_dir else (None, None)

                batch.append((ep, ename, b2, b4, b6, sz, mt, ntype, is_dir))
                total_entries += 1
                if not is_dir:
                    total_files += 1
                    total_uncomp += sz
                    b4_stats[b4][0] += 1
                    b4_stats[b4][1] += sz
                    b6_stats[b6][0] += 1
                    b6_stats[b6][1] += sz
                    if ntype is not None:
                        nested_arch.append((sz, ntype, ep))

                if len(batch) >= 20000:
                    conn.executemany(
                        """INSERT INTO tar_entries(
                            entry_path, entry_name, bucket2, bucket4, bucket6, size, mtime, archive_type, is_dir
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        batch,
                    )
                    conn.commit()
                    batch.clear()
                    if total_entries % 100000 == 0:
                        print(
                            f"[toc] {total_entries:,} entries ({total_files:,} files, {fmt_bytes(total_uncomp)} uncomp) in {time.time() - t0:.1f}s",
                            flush=True,
                        )
                if args.max_entries and total_entries >= args.max_entries:
                    break
    except Exception as exc:
        err_msg = str(exc)
    finally:
        if batch:
            conn.executemany(
                """INSERT INTO tar_entries(
                    entry_path, entry_name, bucket2, bucket4, bucket6, size, mtime, archive_type, is_dir
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                batch,
            )
            conn.commit()
        if args.max_entries:
            if dec_proc and dec_proc.poll() is None:
                dec_proc.terminate()
            if cat_proc.poll() is None:
                cat_proc.terminate()
        if dec_proc:
            dec_proc.wait(timeout=30)
        cat_proc.wait(timeout=30)

    conn.execute("CREATE INDEX idx_tar_name_size ON tar_entries(entry_name, size)")
    conn.execute("CREATE INDEX idx_tar_arch ON tar_entries(archive_type)")
    conn.commit()
    conn.close()

    nested_arch.sort(reverse=True)
    lines = [
        f"# Streaming TOC Report: `{args.rel_path}`",
        "",
        f"- Total entries: **{total_entries:,}** (`{total_files:,}` files)",
        f"- Total uncompressed bytes: **`{fmt_bytes(total_uncomp)}`**",
        f"- Scan elapsed: **{time.time() - t0:.1f}s**",
        f"- Note/Status: `{err_msg or 'COMPLETE'}`",
        "",
        "## Top Depth-4 Buckets",
        "| Folder Prefix (Depth 4) | Files | Uncompressed Size |",
        "|---|---:|---:|",
    ]
    for b, (fc, bs) in sorted(b4_stats.items(), key=lambda kv: -kv[1][1])[:50]:
        lines.append(f"| `{b}` | {fc:,} | `{fmt_bytes(bs)}` |")

    lines.extend([
        "",
        "## Top Depth-6 Buckets",
        "| Folder Prefix (Depth 6) | Files | Uncompressed Size |",
        "|---|---:|---:|",
    ])
    for b, (fc, bs) in sorted(b6_stats.items(), key=lambda kv: -kv[1][1])[:80]:
        lines.append(f"| `{b}` | {fc:,} | `{fmt_bytes(bs)}` |")

    lines.extend([
        "",
        f"## Nested Archives Found Inside ({len(nested_arch)} items, `{fmt_bytes(sum(x[0] for x in nested_arch))}`)",
        "| Size | Type | Inner Path |",
        "|---:|---|---|",
    ])
    for sz, nt, ep in nested_arch[:150]:
        lines.append(f"| `{fmt_bytes(sz)}` | `{nt}` | `{ep}` |")

    args.out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[toc] Finished {total_files:,} files ({fmt_bytes(total_uncomp)}) in {time.time() - t0:.1f}s -> {args.out_md}", flush=True)
    return 0 if not err_msg else 1


if __name__ == "__main__":
    raise SystemExit(main())
