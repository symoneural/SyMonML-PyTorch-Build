#!/usr/bin/env python3
"""Operational CLI for MinIO -> Local NVMe Weight Checkout / Check-In with Audit Trail.

Delegates all lease, SHA-256 verification, and tamper-evident audit logic to
`shared.storage.weight_checkout`. Native C++/CUDA engines only ever receive the
returned local filesystem path.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.storage.weight_checkout import WeightCheckoutManager  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Symon MinIO -> Local NVMe weight checkout/checkin manager with SHA-256 audit trail."
    )
    ap.add_argument("--staging-dir", type=Path, default=None, help="Override local NVMe staging directory.")
    ap.add_argument("--ledger-db", type=Path, default=None, help="Override SQLite WAL ledger DB path.")
    ap.add_argument("--bucket", default=None, help="Override MinIO bucket name.")

    sub = ap.add_subparsers(dest="cmd", required=True)

    p_co = sub.add_parser("checkout", help="Pull weight artifact from MinIO to local NVMe and open lease.")
    p_co.add_argument("object_key", help="MinIO object key (e.g. models/symon-27b/layer0.sm8m).")
    p_co.add_argument("--actor", default="symon-cuda", help="Caller/engine identity.")
    p_co.add_argument("--purpose", default="inference", help="Checkout purpose.")
    p_co.add_argument("--mode", choices=["ro", "rw"], default="ro", help="Shared read-only (ro) or exclusive (rw).")
    p_co.add_argument("--expected-sha256", default=None, help="Optional expected SHA-256 digest.")

    p_ci = sub.add_parser("checkin", help="Verify and check in a lease (optionally uploading back to MinIO).")
    p_ci.add_argument("lease_id", help="Active lease_id from checkout.")
    p_ci.add_argument("--actor", default=None, help="Actor performing check-in.")
    p_ci.add_argument("--upload", action="store_true", help="Upload checked-in file back to MinIO.")
    p_ci.add_argument("--dest-key", default=None, help="Destination MinIO object key when uploading.")
    p_ci.add_argument("--output-path", type=Path, default=None, help="Optional newly generated local output file.")
    p_ci.add_argument("--reclaim-local", action="store_true", help="Remove local staged copy once safely verified.")
    p_ci.add_argument("--note", default="", help="Audit note.")

    p_st = sub.add_parser("status", help="List active or all weight leases.")
    p_st.add_argument("--all", action="store_true", help="Include closed/released leases.")

    p_au = sub.add_parser("audit", help="Display audit trail entries.")
    p_au.add_argument("--limit", type=int, default=50, help="Maximum recent entries.")
    p_au.add_argument("--lease-id", default=None, help="Filter audit events for one lease_id.")

    sub.add_parser("verify-chain", help="Verify SHA-256 tamper-evident hash chain integrity.")

    args = ap.parse_args(argv)
    mgr = WeightCheckoutManager(
        staging_dir=args.staging_dir,
        ledger_path=args.ledger_db,
        default_bucket=args.bucket,
    )

    if args.cmd == "checkout":
        lease = mgr.checkout(
            args.object_key,
            actor=args.actor,
            purpose=args.purpose,
            mode=args.mode,
            bucket=args.bucket,
            expected_sha256=args.expected_sha256,
        )
        print(json.dumps({"ok": True, "lease": lease.to_dict()}, indent=2))
        return 0

    if args.cmd == "checkin":
        res = mgr.checkin(
            args.lease_id,
            actor=args.actor,
            upload=args.upload,
            dest_object_key=args.dest_key,
            output_path=args.output_path,
            reclaim_local=args.reclaim_local,
            note=args.note,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "status":
        leases = mgr.list_leases(active_only=not args.all)
        print(json.dumps({"ok": True, "count": len(leases), "leases": leases}, indent=2))
        return 0

    if args.cmd == "audit":
        events = mgr.audit_log(limit=args.limit, lease_id=args.lease_id)
        print(json.dumps({"ok": True, "count": len(events), "events": events}, indent=2))
        return 0

    if args.cmd == "verify-chain":
        result = mgr.verify_audit_chain()
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 2

    return 1


if __name__ == "__main__":
    sys.exit(main())
