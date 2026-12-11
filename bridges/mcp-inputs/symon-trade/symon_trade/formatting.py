"""Response formatting and small shared helpers for the MCP tools."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


class ResponseFormat(str, Enum):
    """Output format for tool responses."""

    JSON = "json"
    MARKDOWN = "markdown"


def to_json(data: Any) -> str:
    """Compact-but-readable JSON for machine consumption."""
    return json.dumps(data, indent=2, default=str, sort_keys=False)


def cents_to_usd(cents: "int | float | None") -> Optional[str]:
    """Kalshi prices are integer cents (0-100 for a market contract)."""
    if cents is None:
        return None
    return f"${cents / 100:,.2f}"


def ts_to_iso(ts: "int | float | None") -> Optional[str]:
    """Kalshi timestamps are unix seconds."""
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def paginate(
    items: list,
    *,
    total: Optional[int] = None,
    offset: int = 0,
    cursor: Optional[str] = None,
) -> dict:
    """Standard pagination envelope.

    Kalshi list endpoints use *cursor* pagination (opaque ``cursor`` token).
    Some callers prefer offset math; both are supported.
    """
    out: dict[str, Any] = {"count": len(items), "offset": offset, "items": items}
    if total is not None:
        out["total"] = total
        out["has_more"] = total > offset + len(items)
        out["next_offset"] = offset + len(items) if out["has_more"] else None
    if cursor is not None:
        out["cursor"] = cursor
        out["has_more"] = bool(cursor)
    return out
