#!/usr/bin/env python3
"""Fail-closed CLI wrapper for shared.storage.mount_guard.

Proposed ExecStartPre / pre-write guard for minio.service and symon-backup.service.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.storage.mount_guard import (  # noqa: E402
    DEFAULT_MINIO_FSTYPE,
    DEFAULT_MINIO_MOUNT,
    DEFAULT_MINIO_UUID,
    verify_mount_identity,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fail-closed mount identity guard for SymonStack storage writers.")
    ap.add_argument("--mount", default=os.environ.get("SYMON_MINIO_MOUNT", DEFAULT_MINIO_MOUNT))
    ap.add_argument("--uuid", default=os.environ.get("SYMON_MINIO_UUID", DEFAULT_MINIO_UUID))
    ap.add_argument("--fstype", default=os.environ.get("SYMON_MINIO_FSTYPE", DEFAULT_MINIO_FSTYPE))
    ap.add_argument("--require-dir", default=None)
    ap.add_argument("--allow-readonly", action="store_true")
    ap.add_argument("--mountinfo", default=os.environ.get("SYMON_MOUNTINFO_PATH", "/proc/self/mountinfo"))
    ap.add_argument("--uuid-map-json", default=os.environ.get("SYMON_UUID_MAP_JSON", ""), help="Fixture-only source->uuid JSON map")
    ap.add_argument("--skip-dir-stat", action="store_true", help="Fixture-only: validate subpath prefix without stat()")
    args = ap.parse_args(argv)

    resolver = None
    if args.uuid_map_json:
        mapping = json.loads(args.uuid_map_json)
        resolver = lambda src, _mp: mapping.get(src)

    res = verify_mount_identity(
        args.mount,
        expected_uuid=args.uuid or None,
        expected_fstype=args.fstype or None,
        require_rw=not args.allow_readonly,
        require_dir=args.require_dir,
        mountinfo_path=args.mountinfo,
        uuid_resolver=resolver,
        check_dir_exists=not args.skip_dir_stat,
    )
    print(json.dumps(res.to_dict()))
    return res.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
