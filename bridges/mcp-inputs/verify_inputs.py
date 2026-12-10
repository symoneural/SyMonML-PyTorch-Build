#!/usr/bin/env python3
"""Verify bridges/mcp-inputs client catalog and read-only default invariants."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> None:
    cfg = json.loads((ROOT / "clients.json").read_text(encoding="utf-8"))
    clients = cfg.get("clients") or []
    assert cfg.get("role") == "mcp_input_client"
    assert len(clients) >= 2
    for c in clients:
        assert c.get("direction") == "input"
        assert c.get("read_only") is True, f"Client {c.get('id')} must default to read_only"
        assert c.get("default_state") in ("not_configured", "needs_sign_in", "unavailable", "connected")
    print(f"OK: verified {len(clients)} MCP input client descriptor(s) in {ROOT / 'clients.json'}")


if __name__ == "__main__":
    main()
