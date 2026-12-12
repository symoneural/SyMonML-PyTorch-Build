#!/usr/bin/env python3
"""Minimal Symon Application Factory scaffold & registry inspector.

Usage:
  python3 platform/factory/scaffold.py --list
  python3 platform/factory/scaffold.py --archetype backend-service --name demo-svc --out /tmp/factory-demo --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

FACTORY_DIR = Path(__file__).resolve().parent
ARCHETYPES_PATH = FACTORY_DIR / "archetypes.json"
COMPONENTS_PATH = FACTORY_DIR / "component-registry.json"


def load_data() -> tuple[dict, dict]:
    return (
        json.loads(ARCHETYPES_PATH.read_text(encoding="utf-8")),
        json.loads(COMPONENTS_PATH.read_text(encoding="utf-8")),
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Symon Application Factory scaffold tool")
    ap.add_argument("--list", action="store_true", help="List all supported application archetypes")
    ap.add_argument("--archetype", help="Archetype ID from archetypes.json")
    ap.add_argument("--name", help="Project slug (lowercase alphanumeric and hyphens)")
    ap.add_argument("--out", help="Isolated output directory (never inside prod engine/api/data)")
    ap.add_argument("--dry-run", action="store_true", help="Print manifest plan without writing files")
    args = ap.parse_args()

    arch_data, comp_data = load_data()
    arch_map = {a["id"]: a for a in arch_data["archetypes"]}

    if args.list:
        for a in arch_data["archetypes"]:
            print(f"{a['id']:16s} | {a['name']} | cloud={a['symoncloud_category']}")
        return 0

    if not args.archetype or not args.name or not args.out:
        ap.error("--archetype, --name, and --out are required unless --list is set")

    if args.archetype not in arch_map:
        raise SystemExit(f"Unknown archetype: {args.archetype}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,48}", args.name):
        raise SystemExit("Project --name must match [a-z0-9][a-z0-9-]{1,48}")

    out_dir = Path(args.out).resolve()
    arch = arch_map[args.archetype]
    manifest = {
        "project": args.name,
        "archetype": arch["id"],
        "shared_components": arch["shared_components"],
        "build_command": arch["build_command"],
        "test_command": arch["test_command"],
        "symoncloud_category": arch["symoncloud_category"],
        "license": "SymonSaysLLC Proprietary License 1.0 (default — verify via placement-triage)",
        "auto_publish": False,
    }
    if args.dry_run:
        print(json.dumps({"dry_run": True, "target": str(out_dir / args.name), "manifest": manifest}, indent=2))
        return 0

    proj_dir = out_dir / args.name
    proj_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "symon-app.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (proj_dir / "README.md").write_text(
        f"# {args.name}\n\n"
        f"- **Archetype:** `{arch['id']}` ({arch['name']})\n"
        f"- **Shared Components:** {', '.join(arch['shared_components'])}\n"
        f"- **Reference Blueprint:** `{arch['pilot_reference']}`\n"
        f"- **Build Command:** `{arch['build_command']}`\n"
        f"- **Test Command:** `{arch['test_command']}`\n",
        encoding="utf-8",
    )
    print(f"Scaffolded {args.name} ({arch['id']}) -> {proj_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
