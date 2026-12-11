#!/usr/bin/env python3
"""Export untruncated CSV tables of all duplicate files, cloned folders, and scanned archives."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import fmt_bytes


def bucket_tag(top_dir: str) -> str:
    if top_dir == "DELETENOW":
        return "DELETENOW"
    if top_dir == "REVIEWNOW":
        return "REVIEWNOW"
    return "LIVE"


def export_csvs(db_path: Path, summary_json: Path, csv_dir: Path) -> None:
    csv_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    cur = conn.cursor()

    # 1. All exact duplicate files (untruncated)
    hash_groups: defaultdict[tuple[str, int], list[tuple[str, str, str]]] = defaultdict(list)
    for h, sz, rp, td, pd in cur.execute(
        """SELECT COALESCE(NULLIF(md5,''), quick_hash) AS h, size, rel_path, top_dir, parent_dir
           FROM files
           WHERE is_gdoc = 0 AND size > 0 AND COALESCE(NULLIF(md5,''), quick_hash) IS NOT NULL"""
    ):
        hash_groups[(h, sz)].append((rp, td, pd))

    dup_items = sorted(
        ((h, sz, rows) for (h, sz), rows in hash_groups.items() if len(rows) >= 2),
        key=lambda x: ((len(x[2]) - 1) * x[1], x[0]),
        reverse=True,
    )

    with (csv_dir / "exact_duplicate_files.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["group_id", "hash", "size_bytes", "size_human", "copy_count", "waste_bytes", "bucket", "mount_path", "rel_path"])
        for gid, (h, sz, rows) in enumerate(dup_items, start=1):
            waste = (len(rows) - 1) * sz
            for rp, td, _ in sorted(rows):
                w.writerow([gid, h, sz, fmt_bytes(sz), len(rows), waste, bucket_tag(td), f"/home/google/gdrive/{rp}", rp])

    # 2. All scanned compressed archives inventory
    with (csv_dir / "compressed_archives.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "file_id",
                "bucket",
                "archive_type",
                "size_bytes",
                "size_human",
                "scan_status",
                "scan_method",
                "entry_count",
                "uncompressed_bytes",
                "manifest_hash",
                "mount_path",
                "rel_path",
                "error",
            ]
        )
        for r in cur.execute(
            """SELECT f.id, f.top_dir, f.archive_type, f.size, COALESCE(s.status,'not_scanned'),
                      COALESCE(s.scan_method,''), COALESCE(s.entry_count,0), COALESCE(s.uncompressed_bytes,0),
                      COALESCE(s.manifest_hash,''), f.mount_path, f.rel_path, COALESCE(s.error,'')
               FROM files f
               LEFT JOIN archive_scans s ON s.file_id = f.id
               WHERE f.archive_type IS NOT NULL AND f.is_gdoc = 0
               ORDER BY f.size DESC"""
        ):
            w.writerow([r[0], bucket_tag(r[1]), r[2], r[3], fmt_bytes(r[3]), r[4], r[5], r[6], r[7], r[8], r[9], r[10], r[11]])

    # 3. Summary-derived tables (exact clones, near-dups, archive overlaps, extracted archives)
    if summary_json.exists():
        data = json.loads(summary_json.read_text(encoding="utf-8"))

        with (csv_dir / "exact_cloned_folders.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["group_id", "tree_hash", "folder_bytes", "folder_size_human", "file_count", "copy_count", "reclaimable_bytes", "bucket", "rel_path"])
            for gid, g in enumerate(data.get("exact_cloned_folders", []), start=1):
                for f in g["folders"]:
                    w.writerow([gid, g["tree_hash"], g["total_bytes"], fmt_bytes(g["total_bytes"]), g["total_files"], g["count"], g["waste"], f["bucket"], f["path"]])

        with (csv_dir / "near_duplicate_folders.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["shared_bytes", "shared_human", "bucket_a", "folder_a", "bytes_a", "overlap_pct_a", "bucket_b", "folder_b", "bytes_b", "overlap_pct_b"])
            for p in data.get("near_dup_folders", []):
                w.writerow([p["shared_bytes"], fmt_bytes(p["shared_bytes"]), p["bucket_a"], p["folder_a"], p["bytes_a"], p["overlap_pct_a"], p["bucket_b"], p["folder_b"], p["bytes_b"], p["overlap_pct_b"]])

        with (csv_dir / "archives_already_extracted.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["archive_bucket", "archive_path", "archive_type", "archive_size_bytes", "archive_size_human", "coverage_pct", "matched_entries", "entry_count", "uncompressed_bytes", "extracted_folder"])
            for m in data.get("archives_already_extracted", []):
                w.writerow([m["archive_bucket"], m["archive_path"], m["archive_type"], m["archive_size"], fmt_bytes(m["archive_size"]), m["coverage_pct"], m["matched_entries"], m["entry_count"], m["uncompressed_bytes"], m["extracted_folder"]])

        with (csv_dir / "overlapping_archives.csv").open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["shared_uncompressed_bytes", "shared_human", "bucket_a", "archive_a", "size_a", "overlap_pct_a", "bucket_b", "archive_b", "size_b", "overlap_pct_b"])
            for p in data.get("overlapping_archive_pairs", []):
                w.writerow([p["shared_uncompressed_bytes"], fmt_bytes(p["shared_uncompressed_bytes"]), p["bucket_a"], p["archive_a"], p["size_a"], p["overlap_pct_a"], p["bucket_b"], p["archive_b"], p["size_b"], p["overlap_pct_b"]])

    conn.close()
    print(f"[csv] Exported untruncated CSV reports to {csv_dir}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Export full untruncated CSV duplicate and compression reports.")
    parser.add_argument("--db", type=Path, default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/gdrive_index.sqlite"))
    parser.add_argument("--summary-json", type=Path, default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/duplicates_summary.json"))
    parser.add_argument("--csv-dir", type=Path, default=Path("/home/google/SymonStack/scripts/gdrive_dedup/output/csv"))
    args = parser.parse_args()
    export_csvs(args.db, args.summary_json, args.csv_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
