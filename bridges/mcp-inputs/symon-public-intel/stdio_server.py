#!/usr/bin/env python3
"""
bridges/mcp-inputs/symon-public-intel/stdio_server.py
=======================================================
Silent JSON-RPC 2.0 MCP server over pure `stdio` (`stdin`/`stdout`), exposing keyless,
SSRF-hardened, CPU-offloaded intelligence adapters across General, Coding, Science, and Media.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

from providers_code import (  # noqa: E402
    cpu_code_eval_sandbox,
    cve_security_lookup,
    docs_engineering_search,
    github_public_lookup,
    package_registry_lookup,
    stackoverflow_search,
)
from providers_general import (  # noqa: E402
    archive_openlibrary_search,
    gov_records_search,
    public_web_search,
    rss_feed_read,
    web_fetch_extract,
    wiki_lookup,
)
from providers_media import (  # noqa: E402
    media_metadata_inspect,
    media_toolchain_status,
    public_media_search,
    svg_sigil_compose,
)
from providers_science import (  # noqa: E402
    macro_sec_edgar_lookup,
    realtime_earth_weather,
    science_papers_search,
)

SERVER_INFO = {"name": "symon-public-intel", "version": "1.0.0"}
PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "public_web_search",
        "description": "Search the live web using self-hosted SearXNG (if configured) or DuckDuckGo Instant Answer API without API keys.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "web_fetch_extract",
        "description": "Fetch a public HTTP/HTTPS webpage or PDF (SSRF-guarded) and extract clean compacted text with source URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "max_chars": {"type": "integer", "default": 3600},
            },
            "required": ["url"],
        },
    },
    {
        "name": "wiki_lookup",
        "description": "Query Wikipedia, Wikidata entities, and Wiktionary definitions without API keys.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "source": {"type": "string", "enum": ["all", "wikipedia", "wikidata", "wiktionary"], "default": "all"},
                "lang": {"type": "string", "default": "en"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "archive_openlibrary_search",
        "description": "Search Internet Archive and Open Library books/media records without API keys.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "source": {"type": "string", "enum": ["both", "archive", "openlibrary"], "default": "both"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "rss_feed_read",
        "description": "Read and compact an RSS or Atom news/blog feed URL on CPU.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "feed_url": {"type": "string"},
                "limit": {"type": "integer", "default": 8},
            },
            "required": ["feed_url"],
        },
    },
    {
        "name": "gov_records_search",
        "description": "Search public US Federal Register government rules, notices, and executive orders.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "agency": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "github_public_lookup",
        "description": "Inspect public GitHub repositories, stars, license, and README or search public repos without an API key.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "owner/repo e.g. ggml-org/llama.cpp"},
                "query": {"type": "string", "description": "search query if repo omitted"},
                "include_readme": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "stackoverflow_search",
        "description": "Search Stack Overflow questions and answers via public StackExchange API v2.3.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "tagged": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["query"],
        },
    },
    {
        "name": "package_registry_lookup",
        "description": "Look up live package metadata, latest version, and license on PyPI, npm, crates.io, or Go proxy.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ecosystem": {"type": "string", "enum": ["pypi", "npm", "crates.io", "go"]},
                "package_name": {"type": "string"},
            },
            "required": ["ecosystem", "package_name"],
        },
    },
    {
        "name": "docs_engineering_search",
        "description": "Search official documentation indexes for MDN Web Docs, Debian/Linux manpages, NVIDIA CUDA, or PyTorch.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "target": {"type": "string", "enum": ["mdn", "debian", "linux", "cuda", "pytorch"], "default": "mdn"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "cve_security_lookup",
        "description": "Check CVEs or package vulnerabilities against NIST NVD v2.0 and OSV.dev without API keys.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cve_or_package": {"type": "string"},
                "ecosystem": {"type": "string", "default": "pypi"},
            },
            "required": ["cve_or_package"],
        },
    },
    {
        "name": "cpu_code_eval_sandbox",
        "description": "Run deterministic CPU calculations (math AST), Python syntax AST verification, or JSON/OpenAPI schema validation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["math", "python_ast", "json_validate"], "default": "math"},
                "content": {"type": "string"},
            },
            "required": ["mode", "content"],
        },
    },
    {
        "name": "science_papers_search",
        "description": "Search peer-reviewed papers and preprints across arXiv, Crossref DOIs, PubMed, and OpenAlex.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "source": {"type": "string", "enum": ["all", "arxiv", "crossref", "pubmed", "openalex"], "default": "all"},
                "limit": {"type": "integer", "default": 4},
            },
            "required": ["query"],
        },
    },
    {
        "name": "realtime_earth_weather",
        "description": "Query Open-Meteo global weather, NOAA NWS forecasts, USGS real-time earthquakes, or OpenStreetMap Nominatim geocoding.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["weather", "geocode", "earthquakes"], "default": "weather"},
                "location": {"type": "string", "default": ""},
                "latitude": {"type": "number"},
                "longitude": {"type": "number"},
                "limit": {"type": "integer", "default": 5},
            },
        },
    },
    {
        "name": "macro_sec_edgar_lookup",
        "description": "Query World Bank economic indicators or public US SEC EDGAR company filings by 10-digit CIK.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["worldbank", "sec_edgar"], "default": "worldbank"},
                "identifier": {"type": "string", "default": "USA"},
                "indicator": {"type": "string", "default": "NY.GDP.MKTP.CD"},
            },
        },
    },
    {
        "name": "public_media_search",
        "description": "Search Wikimedia Commons, Openverse, and NASA Image Library for public-domain and CC media with licenses.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "source": {"type": "string", "enum": ["all", "openverse", "wikimedia", "nasa"], "default": "all"},
                "limit": {"type": "integer", "default": 4},
            },
            "required": ["query"],
        },
    },
    {
        "name": "media_metadata_inspect",
        "description": "Extract EXIF metadata, PNG tags, and image dimensions from a public image URL on CPU.",
        "inputSchema": {
            "type": "object",
            "properties": {"image_url": {"type": "string"}},
            "required": ["image_url"],
        },
    },
    {
        "name": "svg_sigil_compose",
        "description": "Generate a crisp SVG vector Sigil/sticker deterministically on CPU without GPU inference.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "label": {"type": "string", "default": "SYMON 27B"},
                "subtitle": {"type": "string", "default": "CPU VECTOR SIGIL"},
                "accent_hex": {"type": "string", "default": "#D97757"},
                "shape": {"type": "string", "enum": ["hex", "circle"], "default": "hex"},
            },
        },
    },
    {
        "name": "media_toolchain_status",
        "description": "Inspect installed local FFmpeg, ImageMagick, and SSD-1B imaging pipeline capabilities.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "public_web_search": public_web_search,
    "web_fetch_extract": web_fetch_extract,
    "wiki_lookup": wiki_lookup,
    "archive_openlibrary_search": archive_openlibrary_search,
    "rss_feed_read": rss_feed_read,
    "gov_records_search": gov_records_search,
    "github_public_lookup": github_public_lookup,
    "stackoverflow_search": stackoverflow_search,
    "package_registry_lookup": package_registry_lookup,
    "docs_engineering_search": docs_engineering_search,
    "cve_security_lookup": cve_security_lookup,
    "cpu_code_eval_sandbox": cpu_code_eval_sandbox,
    "science_papers_search": science_papers_search,
    "realtime_earth_weather": realtime_earth_weather,
    "macro_sec_edgar_lookup": macro_sec_edgar_lookup,
    "public_media_search": public_media_search,
    "media_metadata_inspect": media_metadata_inspect,
    "svg_sigil_compose": svg_sigil_compose,
    "media_toolchain_status": media_toolchain_status,
}


def handle_jsonrpc(req: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(req, dict):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid Request: expected JSON object."},
        }
    method = str(req.get("method") or "")
    rid = req.get("id")
    params = req.get("params") if isinstance(req.get("params"), dict) else {}

    if rid is None and method.startswith("notifications/"):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOL_DEFINITIONS}}
    if method == "tools/call":
        name = str(params.get("name") or "").strip()
        args = params.get("arguments") or {}
        if name not in _HANDLERS:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "error": {"code": -32601, "message": f"Unknown tool: {name}"},
            }
        try:
            payload = _HANDLERS[name](**args)
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                    "structuredContent": payload,
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": {
                    "content": [{"type": "text", "text": f"Tool execution error: {exc}"}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_jsonrpc(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
