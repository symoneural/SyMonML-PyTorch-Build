#!/usr/bin/env python3
"""Thin CLI delegating release plan, snapshot, apply, and rollback to shared.release_manifest."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from shared.release_manifest import (  # noqa: E402
    ReleaseGuardError,
    apply_release,
    plan_release,
    rollback_release,
    snapshot_live_release,
    snapshot_prior_commit,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SymonStack unified release manifest tool")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan")
    p_plan.add_argument("--wt", required=True)
    p_plan.add_argument("--live", required=True)

    p_snap = sub.add_parser("snapshot-live")
    p_snap.add_argument("--wt", required=True)
    p_snap.add_argument("--live", required=True)
    p_snap.add_argument("--backup", required=True)

    p_pcom = sub.add_parser("snapshot-commit")
    p_pcom.add_argument("--live", required=True)
    p_pcom.add_argument("--prior-commit", required=True)
    p_pcom.add_argument("--backup", required=True)
    p_pcom.add_argument("--head-ref", default="HEAD")

    p_app = sub.add_parser("apply")
    p_app.add_argument("--wt", required=True)
    p_app.add_argument("--live", required=True)

    p_rb = sub.add_parser("rollback")
    p_rb.add_argument("--live", required=True)
    p_rb.add_argument("--backup", required=True)
    p_rb.add_argument("--dry-run", action="store_true")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            out = plan_release(Path(args.wt), Path(args.live))
        elif args.cmd == "snapshot-live":
            out = snapshot_live_release(Path(args.wt), Path(args.live), Path(args.backup))
        elif args.cmd == "snapshot-commit":
            out = snapshot_prior_commit(
                Path(args.live), args.prior_commit, Path(args.backup), head_ref=args.head_ref
            )
        elif args.cmd == "apply":
            fail_env = os.environ.get("SYMON_DEPLOY_FAIL_AFTER_N", "").strip()
            fail_n = int(fail_env) if fail_env else None
            out = apply_release(Path(args.wt), Path(args.live), fail_after_n=fail_n)
        elif args.cmd == "rollback":
            out = rollback_release(Path(args.live), Path(args.backup), dry_run=bool(args.dry_run))
        else:
            raise ReleaseGuardError(f"Unknown command: {args.cmd}")
    except ReleaseGuardError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 42
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
