#!/usr/bin/env python3
"""Cross-check temprestore_toc.sqlite entries & nested archives against LIVE & REVIEWNOW in gdrive_index.sqlite."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

DEFAULT_INDEX_DB = Path("/home/google/SymonStack/scripts/gdrive_dedup/output/gdrive_index.sqlite")
DEFAULT_TOC_DB = Path("/home/google/SymonStack/scripts/gdrive_dedup/output/temprestore_toc.sqlite")
DEFAULT_OUT_MD = Path("/home/google/SymonStack/scripts/gdrive_dedup/output/TEMPRESTORE_CROSSCHECK.md")
DEFAULT_OUT_JSON = Path("/home/google/SymonStack/scripts/gdrive_dedup/output/temprestore_crosscheck.json")

NOISE_SUBSTRINGS = (
    "/.venv/",
    "/venv/",
    "/node_modules/",
    "/__pycache__/",
    "/.git/",
    "/site-packages/",
    "/dist-packages/",
    "/tmp-glibc/",
    "/tmp-qemu",
    "/sstate-cache/",
    "/sstate-backup/",
    "/downloads/",
    "/.cache/",
)


def is_noise_path(p: str) -> bool:
    low = "/" + p.lower().lstrip("/")
    return any(tok in low for tok in NOISE_SUBSTRINGS)


def main() -> int:
    ap = argparse.ArgumentParser(description="Cross-check temprestore TOC against gdrive_index.")
    ap.add_argument("--index-db", type=Path, default=DEFAULT_INDEX_DB)
    ap.add_argument("--toc-db", type=Path, default=DEFAULT_TOC_DB)
    ap.add_argument("--out-md", type=Path, default=DEFAULT_OUT_MD)
    ap.add_argument("--out-json", type=Path, default=DEFAULT_OUT_JSON)
    args = ap.parse_args()

    idx = sqlite3.connect(f"file:{args.index_db}?mode=ro", uri=True)
    toc = sqlite3.connect(f"file:{args.toc_db}?mode=ro", uri=True)

    live_ns: set[tuple[str, int]] = set()
    live_ns_path: dict[tuple[str, int], str] = {}
    rn_ns: set[tuple[str, int]] = set()
    rn_ns_path: dict[tuple[str, int], str] = {}

    for rel, name, sz in idx.execute(
        "SELECT rel_path, name, size FROM files WHERE is_gdoc=0"
    ):
        key = (name, int(sz))
        if rel.startswith("DELETENOW/"):
            continue
        if rel.startswith("REVIEWNOW/"):
            rn_ns.add(key)
            rn_ns_path.setdefault(key, rel)
        else:
            live_ns.add(key)
            live_ns_path.setdefault(key, rel)

    total_files = 0
    total_bytes = 0
    in_live_files = 0
    in_live_bytes = 0
    in_rn_only_files = 0
    in_rn_only_bytes = 0

    b2_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0, 0, 0])  # tot_n,tot_b,live_n,live_b,uniq_src_n,uniq_src_b
    nested_archives: list[dict[str, object]] = []
    uniq_src_files: list[tuple[int, str]] = []

    for ep, ename, b2, b4, sz, at in toc.execute(
        "SELECT entry_path, entry_name, bucket2, bucket4, size, archive_type FROM tar_entries WHERE is_dir=0"
    ):
        sz = int(sz)
        total_files += 1
        total_bytes += sz
        key = (ename, sz)
        in_live = key in live_ns
        in_rn = key in rn_ns

        st = b2_stats[b2]
        st[0] += 1
        st[1] += sz
        if in_live:
            in_live_files += 1
            in_live_bytes += sz
            st[2] += 1
            st[3] += sz
        elif in_rn:
            in_rn_only_files += 1
            in_rn_only_bytes += sz
        else:
            if not is_noise_path(ep):
                st[4] += 1
                st[5] += sz
                uniq_src_files.append((sz, ep))

        if at and not ename.lower().endswith(".jar") and not is_noise_path(ep):
            nested_archives.append(
                {
                    "entry_path": ep,
                    "entry_name": ename,
                    "bucket2": b2,
                    "bucket4": b4,
                    "size": sz,
                    "archive_type": at,
                    "in_live_ns": in_live,
                    "live_match": live_ns_path.get(key, ""),
                    "in_reviewnow_ns": in_rn,
                    "reviewnow_match": rn_ns_path.get(key, ""),
                }
            )

    nested_archives.sort(key=lambda r: -int(r["size"]))  # type: ignore[arg-type]
    uniq_nested = [r for r in nested_archives if not r["in_live_ns"] and not r["in_reviewnow_ns"]]
    uniq_src_files.sort(reverse=True)

    summary = {
        "total_files": total_files,
        "total_bytes": total_bytes,
        "in_live_ns_files": in_live_files,
        "in_live_ns_bytes": in_live_bytes,
        "in_reviewnow_only_ns_files": in_rn_only_files,
        "in_reviewnow_only_ns_bytes": in_rn_only_bytes,
        "nested_archives_non_noise_count": len(nested_archives),
        "nested_archives_unique_count": len(uniq_nested),
        "nested_archives_unique_bytes": sum(int(r["size"]) for r in uniq_nested),  # type: ignore[arg-type]
        "unique_nested_archives": uniq_nested,
        "all_nested_archives_top100": nested_archives[:100],
    }

    args.out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines = [
        "# temprestore Cross-Check vs LIVE & REVIEWNOW",
        "",
        f"- Total files inside `symon-old-temprestore.tar.gz`: **{total_files:,}** (`{total_bytes / 1073741824:.2f} GiB` uncompressed)",
        f"- Matched in **LIVE** `(name, size)`: **{in_live_files:,}** files (`{in_live_bytes / 1073741824:.2f} GiB`, `{100.0 * in_live_bytes / max(total_bytes, 1):.1f}%`)",
        f"- Matched in **REVIEWNOW-only** `(name, size)`: **{in_rn_only_files:,}** files (`{in_rn_only_bytes / 1073741824:.2f} GiB`)",
        f"- Non-noise nested archives inside `temprestore`: **{len(nested_archives)}** total, **{len(uniq_nested)} unique** (`{sum(int(r['size']) for r in uniq_nested) / 1073741824:.2f} GiB`)",
        "",
        "## Breakdown by bucket2",
        "",
        "| bucket2 | total_files | total_GiB | in_LIVE_GiB | uniq_non_noise_files | uniq_non_noise_GiB |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for b2, (tn, tb, ln, lb, un, ub) in sorted(b2_stats.items(), key=lambda kv: -kv[1][1])[:40]:
        lines.append(
            f"| `{b2}` | {tn:,} | {tb / 1073741824:.2f} | {lb / 1073741824:.2f} | {un:,} | {ub / 1073741824:.2f} |"
        )

    lines += ["", "## UNIQUE Nested Archives inside temprestore (not in LIVE or REVIEWNOW by name+size)", ""]
    lines += ["| MiB | type | entry_path |", "|---:|---|---|"]
    for r in uniq_nested[:150]:
        lines.append(f"| {int(r['size']) / 1048576:.2f} | {r['archive_type']} | `{r['entry_path']}` |")

    lines += ["", "## Largest Unique Non-Noise Non-Archive Files inside temprestore", ""]
    lines += ["| MiB | entry_path |", "|---:|---|"]
    for sz, ep in uniq_src_files[:60]:
        lines.append(f"| {sz / 1048576:.2f} | `{ep}` |")

    args.out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {args.out_md} and {args.out_json}")
    print(
        f"Total={total_files:,} ({total_bytes / 1073741824:.2f} GiB) | "
        f"LIVE={in_live_bytes / 1073741824:.2f} GiB ({100.0 * in_live_bytes / max(total_bytes, 1):.1f}%) | "
        f"UniqNested={len(uniq_nested)} ({sum(int(r['size']) for r in uniq_nested) / 1073741824:.2f} GiB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
