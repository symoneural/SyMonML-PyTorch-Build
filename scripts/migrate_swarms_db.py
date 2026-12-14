#!/usr/bin/env python3
"""Apply idempotent Neon Postgres migrations for Swarms agent runs (`DATABASE_URL`)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

STACK_ROOT = Path(__file__).resolve().parent.parent
API_DIR = STACK_ROOT / "engine" / "api"
for _p in (str(STACK_ROOT), str(API_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from hooks.swarms_store import (
    SwarmsStoreConfigError,
    SwarmsStoreError,
    apply_migrations,
)


def main() -> int:
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        sys.stderr.write("ERROR: DATABASE_URL is not set. Export your Neon Postgres DSN first.\n")
        return 2
    try:
        applied = apply_migrations(dsn)
    except (SwarmsStoreConfigError, SwarmsStoreError) as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 1
    if applied:
        print(f"Applied {len(applied)} migration(s): {', '.join(applied)}")
    else:
        print("Schema already up to date (0 new migrations).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
