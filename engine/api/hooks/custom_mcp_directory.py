"""Find remote MCP servers by service name: SymonStack's official directory first, then the MCP Registry.

- `OFFICIAL_SERVERS`: servers whose URL SymonStack has checked against the provider's own documentation.
- `registry_search`: the official MCP Registry (registry.modelcontextprotocol.io). Its entries are
  published by whoever owns the listed namespace, so the publisher name is passed through for display.
Only remote Streamable HTTP servers are returned (stdio servers can't run from a website), and remotes that
require custom request headers (usually API keys) are skipped because SymonStack connects with OAuth.
"""
from __future__ import annotations

import re
import urllib.parse
from typing import Any

from engine.api.hooks.custom_mcp_oauth import SafeHttp

REGISTRY_SEARCH_URL = "https://registry.modelcontextprotocol.io/v0/servers"

OFFICIAL_SERVERS: dict[str, dict[str, str]] = {
    "kalshi": {
        "name": "Kalshi",
        "url": "https://api.elections.kalshi.com/mcp",
        "docs_url": "https://docs.kalshi.com/getting_started/mcp",
        "website": "https://kalshi.com",
    },
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def find_official(service: str) -> dict[str, str] | None:
    key = _norm(service)
    if not key:
        return None
    for slug, entry in OFFICIAL_SERVERS.items():
        if key == slug or slug in key or key == _norm(entry["name"]):
            return {**entry, "source": "official"}
    return None


def registry_search(http: SafeHttp, query: str, *, limit: int = 6) -> list[dict[str, Any]]:
    """Search the MCP Registry; returns de-duplicated remote servers (latest versions only)."""
    q = str(query or "").strip()
    if not q:
        return []
    url = f"{REGISTRY_SEARCH_URL}?{urllib.parse.urlencode({'search': q, 'limit': 40})}"
    data = http.get_json(url) or {}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in data.get("servers") or []:
        if not isinstance(item, dict):
            continue
        meta = (item.get("_meta") or {}).get("io.modelcontextprotocol.registry/official") or {}
        if meta.get("isLatest") is False or meta.get("status") not in (None, "active"):
            continue
        srv = item.get("server") if isinstance(item.get("server"), dict) else item
        for remote in srv.get("remotes") or []:
            if not isinstance(remote, dict) or remote.get("type") != "streamable-http":
                continue
            r_url = str(remote.get("url") or "")
            if not r_url.startswith("https://") or "{" in r_url or r_url in seen:
                continue
            if any(isinstance(h, dict) and h.get("isRequired") for h in remote.get("headers") or []):
                continue
            seen.add(r_url)
            out.append(
                {
                    "source": "registry",
                    "registry_name": str(srv.get("name") or ""),
                    "name": str(srv.get("title") or srv.get("name") or ""),
                    "description": str(srv.get("description") or ""),
                    "url": r_url,
                    "website": str(srv.get("websiteUrl") or ""),
                    "repository": str((srv.get("repository") or {}).get("url") or ""),
                    "version": str(srv.get("version") or ""),
                }
            )
            break
        if len(out) >= limit:
            break
    return out
