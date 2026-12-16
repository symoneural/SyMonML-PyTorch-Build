#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-SymonSaysLLC-Proprietary-1.0
# Copyright 2026 SymonSaysLLC
"""Operational CLI for SymonBuild (`engine.app.symonbuild`).

Usage:
  python3 scripts/symonbuild.py [status] [--json]
  python3 scripts/symonbuild.py cooker-live [--json] [--fail-if-live]
  python3 scripts/symonbuild.py bitbakes [--json]
  python3 scripts/symonbuild.py devtools [--json]
  python3 scripts/symonbuild.py configs [--json]
  python3 scripts/symonbuild.py layers [--json]
  python3 scripts/symonbuild.py buildable [--json] [--strict]
  python3 scripts/symonbuild.py serve [--host 127.0.0.1] [--port 8828]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

STACK_ROOT = Path(__file__).resolve().parent.parent
if str(STACK_ROOT) not in sys.path:
    sys.path.insert(0, str(STACK_ROOT))

from engine.app.symonbuild import cooker as C


def _print_json(data: dict[str, Any]) -> None:
    print(json.dumps(data, indent=2))


def _print_status(
    live: dict[str, Any],
    build: dict[str, Any],
    bb: dict[str, Any],
    dv: dict[str, Any],
    cf: dict[str, Any],
    ly: dict[str, Any],
) -> None:
    print("== SymonBuild Capability Status ==")
    print(f"  cooker-live : {'LIVE' if live['live'] else 'idle'} ({live['why']})")
    print(f"  recipes R2  : {'SAFE to edit' if live['safe_to_edit_recipes'] else 'DO NOT EDIT (cooker live)'}")
    print(f"  buildable   : {'YES' if build['buildable'] else 'NO'} ({build['why']})")
    print(f"  bitbakes    : {bb['version_spread']}")
    print(f"  devtools    : {dv['why']}")
    print(f"  configs     : {cf['why']}")
    print(f"  layers      : {ly['why']}")
    if build["blocked_by"]:
        print(f"  blocked_by  : {', '.join(build['blocked_by'])}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="symonbuild",
        description="Read-only OpenEmbedded / BitBake build-capability inspector and R2 cooker guard.",
    )
    sub = parser.add_subparsers(dest="command")

    for name in ("status", "bitbakes", "devtools", "configs", "layers"):
        sp = sub.add_parser(name)
        sp.add_argument("--json", action="store_true", help="Emit JSON output")

    sp_live = sub.add_parser("cooker-live", help="Check /proc for live BitBake cookers (R2 guard)")
    sp_live.add_argument("--json", action="store_true", help="Emit JSON output")
    sp_live.add_argument(
        "--fail-if-live",
        action="store_true",
        help="Exit 2 when any BitBake cooker process is live",
    )

    sp_build = sub.add_parser("buildable", help="Evaluate build preconditions")
    sp_build.add_argument("--json", action="store_true", help="Emit JSON output")
    sp_build.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 when buildable is false",
    )

    sp_serve = sub.add_parser("serve", help="Run standalone /api/symonbuild HTTP service")
    sp_serve.add_argument("--host", default=os.environ.get("SYM_BUILD_HOST", "127.0.0.1"))
    sp_serve.add_argument("--port", type=int, default=int(os.environ.get("SYM_BUILD_PORT", "8828")))

    args = parser.parse_args(argv)
    cmd = args.command or "status"

    if cmd == "serve":
        os.environ["SYM_BUILD_HOST"] = str(args.host)
        os.environ["SYM_BUILD_PORT"] = str(args.port)
        import uvicorn
        from engine.api.routes.symonbuild import create_standalone_app

        uvicorn.run(create_standalone_app(), host=str(args.host), port=int(args.port))
        return 0

    if cmd == "status":
        live = C.cooker_live()
        bb = C.bitbakes()
        dv = C.devtools()
        cf = C.configs()
        ly = C.layers()
        build = C.buildable()
        if getattr(args, "json", False):
            _print_json({
                "cooker_live": live,
                "buildable": build,
                "bitbakes": bb,
                "devtools": dv,
                "configs": cf,
                "layers": ly,
            })
        else:
            _print_status(live, build, bb, dv, cf, ly)
        return 0

    if cmd == "cooker-live":
        res = C.cooker_live()
        if args.json:
            _print_json(res)
        else:
            state = "LIVE" if res["live"] else "IDLE"
            print(f"{state}: {res['why']} (safe_to_edit_recipes={res['safe_to_edit_recipes']})")
        return 2 if (args.fail_if_live and res["live"]) else 0

    if cmd == "buildable":
        res = C.buildable()
        if args.json:
            _print_json(res)
        else:
            print(f"{'BUILDABLE' if res['buildable'] else 'BLOCKED'}: {res['why']}")
            for pre in res["preconditions"]:
                mark = "MET" if pre["met"] else "NOT"
                print(f"  {mark}  {pre['name']}")
        return 1 if (args.strict and not res["buildable"]) else 0

    dispatch = {
        "bitbakes": C.bitbakes,
        "devtools": C.devtools,
        "configs": C.configs,
        "layers": C.layers,
    }
    res = dispatch[cmd]()
    if args.json:
        _print_json(res)
    else:
        _print_json(res)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
