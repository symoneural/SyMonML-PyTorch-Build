"""Symon Mining Control (`engine.app.mining`) — First-party ASIC fleet monitoring,
profitability modeling, vendor API adapters, and triple-gated developer-fee engine.

Security boundaries:
- Strictly separated from live commercial billing SQLite databases and Symon 27B GPU VRAM.
- Never flashes physical miners or modifies firmware without explicit operator authorization.
- Developer-fee share redirection is hardcoded OFF (`effective_bps == 0`) pending explicit
  customer consent AND formal business approval.
"""
from __future__ import annotations

from . import adapters, devfee, fleet, profitability
from .routes import router, status

__all__ = [
    "adapters",
    "devfee",
    "fleet",
    "profitability",
    "router",
    "status",
]
