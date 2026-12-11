#!/usr/bin/env python3
"""Verify the pinned contract against Kalshi's LIVE spec — the handshake, as a CLI.

Exit code 0 when the contract matches, 2 on drift (so it gates CI). Use --warn to
always exit 0 but still print the drift report.

Usage:
    python scripts/verify_contract.py
    python scripts/verify_contract.py --warn
    python scripts/verify_contract.py --url <openapi-url> --contract <path>
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from symon_trade import handshake as hs
from symon_trade.config import DEFAULT_OPENAPI_URL
from scripts.pin_contract import fetch_spec

_DEFAULT_CONTRACT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "symon_trade", "contract.json"
)


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify pinned contract vs live Kalshi spec")
    ap.add_argument("--url", default=DEFAULT_OPENAPI_URL)
    ap.add_argument("--contract", default=_DEFAULT_CONTRACT)
    ap.add_argument("--warn", action="store_true", help="exit 0 even on drift")
    args = ap.parse_args()

    contract = hs.load_contract(args.contract)
    print(f"fetching {args.url} ...", file=sys.stderr)
    spec = fetch_spec(args.url)
    report = hs.verify(contract, spec, source_url=args.url)
    print(json.dumps(report, indent=2))

    if report["ok"] or args.warn:
        sys.exit(0)
    print("\nDRIFT DETECTED — review, then re-pin with scripts/pin_contract.py", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
