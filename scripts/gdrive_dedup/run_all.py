#!/usr/bin/env python3
"""End-to-end runner: index mounted /home/google/gdrive, scan compressions, and analyze duplicates."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_step(cmd: list[str]) -> None:
    print(f"\n>>> Running: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run full duplicate & compression analysis on /home/google/gdrive")
    parser.add_argument("--mount", default="/home/google/gdrive")
    parser.add_argument("--engine", choices=["hybrid", "mount"], default="hybrid")
    parser.add_argument("--subpath", default="")
    parser.add_argument("--max-mount-stream-mb", type=int, default=64)
    parser.add_argument("--max-stream-gb", type=float, default=8.0)
    parser.add_argument("--peek-mb", type=int, default=16)
    parser.add_argument("--min-overlap-mb", type=float, default=5.0)
    parser.add_argument("--skip-index", action="store_true")
    parser.add_argument("--skip-compressions", action="store_true")
    args = parser.parse_args()

    out_dir = HERE / "output"
    db_path = out_dir / "gdrive_index.sqlite"
    md_path = out_dir / "DEDUPLICATION_REPORT.md"
    json_path = out_dir / "duplicates_summary.json"

    if not args.skip_index:
        run_step(
            [
                sys.executable,
                "-u",
                str(HERE / "scan_gdrive_index.py"),
                "--mount",
                args.mount,
                "--engine",
                args.engine,
                "--subpath",
                args.subpath,
                "--db",
                str(db_path),
            ]
        )

    if not args.skip_compressions:
        run_step(
            [
                sys.executable,
                "-u",
                str(HERE / "scan_compressions.py"),
                "--mount",
                args.mount,
                "--db",
                str(db_path),
                "--max-mount-stream-mb",
                str(args.max_mount_stream_mb),
                "--max-stream-gb",
                str(args.max_stream_gb),
                "--peek-mb",
                str(args.peek_mb),
            ]
        )

    run_step(
        [
            sys.executable,
            "-u",
            str(HERE / "analyze_duplicates.py"),
            "--db",
            str(db_path),
            "--out-md",
            str(md_path),
            "--out-json",
            str(json_path),
            "--min-overlap-mb",
            str(args.min_overlap_mb),
        ]
    )

    run_step(
        [
            sys.executable,
            "-u",
            str(HERE / "export_csv_reports.py"),
            "--db",
            str(db_path),
            "--summary-json",
            str(json_path),
            "--csv-dir",
            str(out_dir / "csv"),
        ]
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
