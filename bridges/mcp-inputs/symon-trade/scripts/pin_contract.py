#!/usr/bin/env python3
"""Pin the Kalshi contract from the LIVE OpenAPI spec.

Run this on a networked machine (the shell in Claude's sandbox is firewalled from
docs.kalshi.com). It downloads the spec, parses every endpoint + a response-schema
snapshot, and writes symon_trade/contract.json. Review the diff before committing
a re-pin — that review is how you consciously accept a Kalshi beta change instead
of silently inheriting it.

Usage:
    python scripts/pin_contract.py                       # prod spec -> symon_trade/contract.json
    python scripts/pin_contract.py --url <openapi-url> --out <path>
    python scripts/pin_contract.py --diff                 # pin to a temp + show diff vs current
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx
import yaml

from symon_trade import handshake as hs
from symon_trade.config import DEFAULT_OPENAPI_URL

_DEFAULT_OUT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "symon_trade", "contract.json"
)


def fetch_spec(url: str) -> dict:
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return yaml.safe_load(resp.text)


def main() -> None:
    ap = argparse.ArgumentParser(description="Pin Kalshi contract from live OpenAPI spec")
    ap.add_argument("--url", default=DEFAULT_OPENAPI_URL)
    ap.add_argument("--out", default=_DEFAULT_OUT)
    ap.add_argument("--diff", action="store_true", help="show diff vs the current contract and do not overwrite")
    args = ap.parse_args()

    print(f"fetching {args.url} ...", file=sys.stderr)
    spec = fetch_spec(args.url)
    new_contract = hs.pin_from_spec(spec, source_url=args.url)
    print(f"parsed {new_contract['endpoint_count']} endpoints "
          f"(spec version {new_contract.get('spec_version')})", file=sys.stderr)

    if args.diff and os.path.exists(args.out):
        current = hs.load_contract(args.out)
        report = hs.diff_contracts(current, new_contract)
        import json
        print(json.dumps(report, indent=2))
        print("\n(--diff: contract.json NOT modified)", file=sys.stderr)
        sys.exit(0 if report["ok"] else 2)

    hs.save_contract(args.out, new_contract)
    print(f"wrote {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
