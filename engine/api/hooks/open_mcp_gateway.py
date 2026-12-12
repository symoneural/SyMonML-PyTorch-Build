"""
engine/api/hooks/open_mcp_gateway.py
====================================
Unified, CPU-offloaded, SSRF-hardened Open MCP & Internet Intelligence Gateway
for SyMoNeuRaL (shared across Chat, Code, and Image interfaces).

Supports:
  - Remote keyless Streamable HTTP & SSE MCP servers (`Mcp-Session-Id` + SSE decoding)
  - Local `stdio` JSON-RPC 2.0 MCP servers (official & open-source packages + symon-public-intel)
  - SQLite WAL persistent TTL response caching with hit/miss/byte-saved/token-saved metrics
  - Per-server token-bucket rate limiting, timeouts, and execution budgets
  - Strict SSRF private-network blocking & prompt-injection delimiter wrapping
  - Admin registry persistence (`open_mcp_registry.json`) for toggles, categories, and probes
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_REGISTRY_FILE = REPO_ROOT / "engine" / "api" / "data" / "open_mcp_registry.json"
DEFAULT_CACHE_DB = REPO_ROOT / "engine" / "api" / "data" / "open_mcp_cache.sqlite3"
SANDBOX_DIR = Path("/tmp/symon-public-sandbox")
PLAYWRIGHT_OUT_DIR = Path("/tmp/symon-playwright-out")

_TOOL_PATH_PREFIX = "/home/google/.local/bin:/usr/local/n/versions/node/24.19.0/bin:/usr/local/bin:/usr/bin:/bin"
_NPX_BIN = "/usr/local/n/versions/node/24.19.0/bin/npx"
if not Path(_NPX_BIN).is_file():
    _NPX_BIN = "npx"
_UVX_BIN = "/home/google/.local/bin/uvx"
if not Path(_UVX_BIN).is_file():
    _UVX_BIN = "uvx"

VALID_CATEGORIES = ("chat", "code", "image")
VALID_PRIVACY_MODES = ("standard", "direct_web", "zero_egress", "offline")
PRIVACY_MODE_ALIASES = {
    "local_only": "direct_web",
    "anonymous": "direct_web",
    "strict_local": "zero_egress",
    "full": "standard",
}

# Exact (server_id, tool_name) pairs guaranteed to perform ZERO outbound network requests.
ZERO_EGRESS_TOOL_PAIRS: set[tuple[str, str]] = {
    ("symon_public_intel", "cpu_code_eval_sandbox"),
    ("symon_public_intel", "svg_sigil_compose"),
    ("symon_public_intel", "media_toolchain_status"),
    ("mcp_ref_time", "get_current_time"),
    ("mcp_ref_time", "convert_time"),
    ("mcp_ref_time", "get_time_ago"),
}
ZERO_EGRESS_ADMIN_SERVERS: set[str] = {"mcp_ref_memory", "mcp_ref_git", "mcp_ref_filesystem"}


def normalize_privacy_mode(raw: str | None) -> str:
    clean = str(raw or "standard").strip().lower()
    clean = PRIVACY_MODE_ALIASES.get(clean, clean)
    return clean if clean in VALID_PRIVACY_MODES else "standard"


def tool_network_egress(server_id: str, tool_name: str, transport: str) -> str:
    """Classify where a tool sends customer inputs: 'none', 'direct_web', or 'remote_mcp'."""
    sid = str(server_id or "").strip()
    tname = str(tool_name or "").strip()
    if sid in ZERO_EGRESS_ADMIN_SERVERS or (sid, tname) in ZERO_EGRESS_TOOL_PAIRS:
        return "none"
    if str(transport or "").strip().lower() == "stdio":
        return "direct_web"
    return "remote_mcp"


def server_network_egress(srv: dict[str, Any]) -> str:
    sid = str(srv.get("id") or "")
    if sid in ZERO_EGRESS_ADMIN_SERVERS or sid == "mcp_ref_time":
        return "none"
    if sid == "symon_public_intel":
        return "mixed"
    if str(srv.get("transport") or "").strip().lower() == "stdio":
        return "direct_web"
    return "remote_mcp"


# Automatic fallback chains when a primary server rate-limits, errors, cools down,
# or is bypassed under `direct_web` privacy mode. Each entry is
# (fallback_server_id, fallback_tool_name, args_mapper).
FALLBACK_CHAINS: dict[tuple[str, str], list[tuple[str, str, Any]]] = {
    ("exa_mcp", "web_search_exa"): [
        ("free_search_mcp", "search", lambda a: {"query": str(a.get("query") or "")}),
        (
            "symon_public_intel",
            "public_web_search",
            lambda a: {"query": str(a.get("query") or ""), "limit": int(a.get("numResults") or 4)},
        ),
    ],
    ("exa_mcp", "web_fetch_exa"): [
        (
            "symon_public_intel",
            "web_fetch_extract",
            lambda a: {
                "url": str((a.get("urls") or [a.get("url") or ""])[0] if isinstance(a.get("urls"), list) else a.get("url") or ""),
                "max_chars": int(a.get("maxCharacters") or 2600),
            },
        ),
    ],
    ("free_search_mcp", "search"): [
        ("symon_public_intel", "public_web_search", lambda a: {"query": str(a.get("query") or ""), "limit": 4}),
    ],
    ("deepwiki_mcp", "ask_wiki_question"): [
        (
            "symon_public_intel",
            "github_public_lookup",
            lambda a: {
                "repo": str(a.get("repoName") or "") if "/" in str(a.get("repoName") or "") else "",
                "query": str(a.get("question") or a.get("repoName") or ""),
            },
        ),
    ],
    ("context7_mcp", "query-docs"): [
        (
            "symon_public_intel",
            "package_registry_lookup",
            lambda a: {
                "ecosystem": "pypi",
                "package_name": str(a.get("libraryName") or str(a.get("libraryId") or "").strip("/").split("/")[-1]),
            },
        ),
    ],
    ("arxiv_public_mcp", "arxiv_search_papers"): [
        (
            "symon_public_intel",
            "science_papers_search",
            lambda a: {"query": str(a.get("query") or ""), "source": "arxiv", "limit": int(a.get("max_results") or 4)},
        ),
    ],
    ("weather_openmeteo_mcp", "current_weather"): [
        (
            "symon_public_intel",
            "realtime_earth_weather",
            lambda a: {"location": str(a.get("city") or a.get("location") or a.get("query") or ""), "kind": "weather"},
        ),
    ],
}

_CONTROL_INJECT_RE = re.compile(
    r"(?:<\|im_start\|>|<\|im_end\|>|<\|endoftext\|>|<\|tool_call\|>|<tool_call>|</tool_call>|<\|thought\|>|<\/\|thought\|>)"
)
_ROLE_LINE_RE = re.compile(r"(?im)^(?:system|assistant|developer|user)\s*:\s*")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ip_blocked(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return True
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified


def is_safe_public_url(raw_url: str) -> tuple[bool, str]:
    """Ensure external URLs target public routable IPs only (SSRF / metadata protection)."""
    url = (raw_url or "").strip()
    if not url:
        return False, "Empty URL"
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception as exc:
        return False, f"Malformed URL: {exc}"
    if parsed.scheme not in ("http", "https"):
        return False, f"Scheme {parsed.scheme!r} blocked"
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "localhost.localdomain", "metadata.google.internal") or host.endswith((".local", ".internal")):
        return False, f"Host {host!r} blocked (private/local)"
    try:
        ipaddress.ip_address(host.split("%")[0])
        return (False, f"IP {host} blocked") if _ip_blocked(host) else (True, url)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return False, f"DNS error for {host}: {exc}"
    for _fam, _tp, _pr, _canon, sa in infos:
        if _ip_blocked(sa[0]):
            return False, f"DNS resolved {host} to blocked private IP {sa[0]}"
    return True, url


def sanitize_external_content(text: str, max_chars: int = 2600) -> str:
    """Strip token/role injection markers & control chars from external MCP outputs."""
    clean = _CONTROL_INJECT_RE.sub("", str(text or ""))
    clean = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\ufeff]", "", clean)
    clean = _ROLE_LINE_RE.sub("[quoted-role]: ", clean)
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
    if len(clean) > max_chars:
        clean = clean[: max(0, max_chars - 3)].rstrip() + "..."
    return clean


def _parse_mcp_http_payload(raw_text: str) -> dict[str, Any]:
    raw = (raw_text or "").strip()
    if not raw:
        return {}
    if raw.startswith("{"):
        return json.loads(raw)
    last_obj: dict[str, Any] = {}
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("data:"):
            payload = s[5:].strip()
            if payload and payload != "[DONE]":
                try:
                    parsed = json.loads(payload)
                    if isinstance(parsed, dict):
                        last_obj = parsed
                except json.JSONDecodeError:
                    continue
    return last_obj


def default_open_mcp_servers() -> list[dict[str, Any]]:
    """Curated, live-verified keyless public remote & local stdio MCP server definitions."""
    intel_script = str(REPO_ROOT / "bridges" / "mcp-inputs" / "symon-public-intel" / "stdio_server.py")
    return [
        {
            "id": "symon_public_intel",
            "name": "SyMoNeuRaL Keyless Public Intel",
            "transport": "stdio",
            "endpoint": f"python3 {intel_script}",
            "command": [sys.executable or "/usr/bin/python3", intel_script],
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["chat", "code", "image"],
            "license": "Apache-2.0",
            "rate_limit_rpm": 120,
            "cache_ttl_sec": 900,
            "timeout_sec": 16,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "description": "CPU-offloaded public adapters: Wikipedia/Wikidata, Archive/OpenLibrary, RSS/HTML/PDF, Federal Register, GitHub, StackOverflow, PyPI/npm/crates/Go, MDN/CUDA/PyTorch/Debian, OSV/NVD CVEs, AST math/syntax sandbox, arXiv/Crossref/PubMed/OpenAlex, NOAA/Open-Meteo/USGS/OSM, WorldBank/SEC EDGAR, Wikimedia Commons/Openverse/NASA/EXIF/SVG.",
            "keywords": ["wikipedia", "wikidata", "wiktionary", "archive", "openlibrary", "rss", "pdf", "federal register", "gov", "github", "stackoverflow", "pypi", "npm", "crates", "rust", "golang", "mdn", "cuda", "pytorch", "debian", "linux", "cve", "osv", "vulnerability", "math", "calculate", "syntax", "arxiv", "crossref", "pubmed", "openalex", "noaa", "weather", "earthquake", "usgs", "osm", "map", "worldbank", "gdp", "sec", "edgar", "wikimedia", "openverse", "nasa", "exif", "svg", "sigil", "sticker", "image"],
        },
        {
            "id": "exa_mcp",
            "name": "Exa Public Web Search MCP",
            "transport": "streamable_http",
            "endpoint": "https://mcp.exa.ai/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["chat", "code", "image"],
            "license": "Exa Hosted Public MCP (No-Auth Tier)",
            "rate_limit_rpm": 30,
            "cache_ttl_sec": 300,
            "timeout_sec": 15,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["web_search_exa", "web_fetch_exa"],
            "description": "Official hosted Exa MCP for semantic web search and full-page content retrieval.",
            "keywords": ["search", "web", "latest", "news", "current", "online", "look up", "article", "url"],
        },
        {
            "id": "deepwiki_mcp",
            "name": "DeepWiki GitHub Intelligence MCP",
            "transport": "streamable_http",
            "endpoint": "https://mcp.deepwiki.com/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["code", "chat"],
            "license": "DeepWiki Public Read-Only MCP",
            "rate_limit_rpm": 40,
            "cache_ttl_sec": 1800,
            "timeout_sec": 16,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["ask_wiki_question", "read_wiki_contents", "read_wiki_structure"],
            "description": "Hosted DeepWiki MCP indexing public GitHub repository architecture and Q&A.",
            "keywords": ["github", "repository", "repo", "architecture", "deepwiki", "source", "llama.cpp", "fastapi"],
        },
        {
            "id": "gitmcp_docs",
            "name": "GitMCP Repository Docs MCP",
            "transport": "streamable_http",
            "endpoint": "https://gitmcp.io/docs",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["code"],
            "license": "Apache-2.0 (GitMCP Hosted)",
            "rate_limit_rpm": 25,
            "cache_ttl_sec": 1800,
            "timeout_sec": 26,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": False,
            "allowed_tools": [
                "match_common_libs_owner_repo_mapping",
                "fetch_generic_documentation",
                "search_generic_documentation",
                "search_generic_code",
                "fetch_generic_url_content",
            ],
            "description": "Public GitMCP docs & repository code search server (note: cold responses can take ~15-22s).",
            "keywords": ["gitmcp", "library docs", "github code", "repository documentation", "code search"],
        },
        {
            "id": "microsoft_learn_mcp",
            "name": "Microsoft Learn Docs MCP",
            "transport": "streamable_http",
            "endpoint": "https://learn.microsoft.com/api/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["code", "chat"],
            "license": "Microsoft Open Learn API",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 1800,
            "timeout_sec": 14,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["microsoft_docs_search", "microsoft_docs_fetch", "microsoft_code_sample_search"],
            "description": "Official Microsoft Learn MCP for Windows, .NET, Azure, C#, TypeScript, and Microsoft SDKs.",
            "keywords": ["microsoft", "azure", "dotnet", ".net", "windows", "powershell", "wsl", "csharp"],
        },
        {
            "id": "huggingface_mcp",
            "name": "Hugging Face Hub MCP",
            "transport": "streamable_http",
            "endpoint": "https://huggingface.co/mcp",
            "auth_required": False,
            "auth_status": "keyless_public_subset",
            "visibility": "public",
            "categories": ["code", "chat", "image"],
            "license": "Hugging Face Public MCP",
            "rate_limit_rpm": 45,
            "cache_ttl_sec": 1200,
            "timeout_sec": 14,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["hub_repo_details", "hf_fs"],
            "description": "Official Hugging Face public repo/dataset/model card lookup (read-only anonymous subset; hf_whoami excluded).",
            "keywords": ["huggingface", "hf", "model", "dataset", "gguf", "qwen", "safetensors", "diffusers", "weights"],
        },
        {
            "id": "context7_mcp",
            "name": "Context7 Library Docs MCP",
            "transport": "streamable_http",
            "endpoint": "https://mcp.context7.com/mcp",
            "auth_required": False,
            "auth_status": "keyless_rate_limited",
            "visibility": "public",
            "categories": ["code"],
            "license": "MIT (Upstash Hosted Anonymous Tier)",
            "rate_limit_rpm": 30,
            "cache_ttl_sec": 1800,
            "timeout_sec": 15,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["resolve-library-id", "query-docs"],
            "description": "Current programming library docs and API examples (anonymous tier subject to fair-use rate limits).",
            "keywords": ["docs", "documentation", "library", "sdk", "api reference", "fastapi", "react", "vite", "pytorch", "rust"],
        },
        {
            "id": "cloudflare_docs_mcp",
            "name": "Cloudflare Docs MCP",
            "transport": "streamable_http",
            "endpoint": "https://docs.mcp.cloudflare.com/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["code"],
            "license": "Cloudflare Open Docs MCP",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 3600,
            "timeout_sec": 12,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["search_cloudflare_documentation", "migrate_pages_to_workers_guide"],
            "description": "Discovered via MCP Registry: official Cloudflare Workers, KV, R2, and Tunnels documentation.",
            "keywords": ["cloudflare", "workers", "wrangler", "r2", "tunnel", "pages"],
        },
        {
            "id": "astro_docs_mcp",
            "name": "Astro Docs MCP",
            "transport": "streamable_http",
            "endpoint": "https://mcp.docs.astro.build/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["code"],
            "license": "MIT (Official Astro)",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 3600,
            "timeout_sec": 12,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": False,
            "allowed_tools": ["search_astro_docs"],
            "description": "Discovered via MCP Registry: official Astro framework documentation.",
            "keywords": ["astro"],
        },
        {
            "id": "svelte_docs_mcp",
            "name": "Svelte 5 Docs & Autofixer MCP",
            "transport": "streamable_http",
            "endpoint": "https://mcp.svelte.dev/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["code"],
            "license": "MIT (Official Svelte)",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 3600,
            "timeout_sec": 12,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": False,
            "allowed_tools": ["get-documentation", "list-sections", "svelte-autofixer"],
            "description": "Discovered via MCP Registry: official Svelte documentation & Svelte 5 code autofixer.",
            "keywords": ["svelte", "sveltekit"],
        },
        {
            "id": "arxiv_public_mcp",
            "name": "arXiv Research MCP",
            "transport": "streamable_http",
            "endpoint": "https://arxiv.caseyjhand.com/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["chat", "code"],
            "license": "MIT (cyanheads/arxiv-mcp-server)",
            "rate_limit_rpm": 30,
            "cache_ttl_sec": 1800,
            "timeout_sec": 14,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["arxiv_search_papers", "arxiv_get_metadata", "arxiv_read_paper", "arxiv_list_categories"],
            "description": "Discovered via MCP Registry: search, metadata lookup, and paper reading over arXiv preprints.",
            "keywords": ["arxiv", "paper", "preprint", "research", "transformer", "quantization", "llm"],
        },
        {
            "id": "wikipedia_public_mcp",
            "name": "Wikipedia Public MCP",
            "transport": "streamable_http",
            "endpoint": "https://wikipedia.caseyjhand.com/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["chat"],
            "license": "MIT (cyanheads/wikipedia-mcp-server)",
            "rate_limit_rpm": 40,
            "cache_ttl_sec": 1800,
            "timeout_sec": 14,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["wikipedia_search_articles", "wikipedia_get_summary", "wikipedia_get_article", "wikipedia_get_sections"],
            "description": "Discovered via MCP Registry: keyless structured Wikipedia search, summaries, and articles.",
            "keywords": ["wikipedia", "encyclopedia", "who is", "what is", "history", "biography"],
        },
        {
            "id": "package_registry_mcp",
            "name": "npm / PyPI / crates.io Packages MCP",
            "transport": "streamable_http",
            "endpoint": "https://package.datakoot.com/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["code"],
            "license": "Public Read-Only Registry MCP",
            "rate_limit_rpm": 45,
            "cache_ttl_sec": 900,
            "timeout_sec": 12,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["package_info", "package_versions", "package_downloads", "package_dependencies", "package_health", "package_search"],
            "description": "Discovered via MCP Registry: cross-registry package versions, dependencies, and downloads.",
            "keywords": ["pypi", "npm", "crates", "crate", "package", "dependency", "version", "downloads"],
        },
        {
            "id": "weather_openmeteo_mcp",
            "name": "Open-Meteo Public Weather MCP",
            "transport": "streamable_http",
            "endpoint": "https://demo-weather.sidetrip.ai/mcp",
            "auth_required": False,
            "auth_status": "keyless_public",
            "visibility": "public",
            "categories": ["chat"],
            "license": "CC BY 4.0 Open-Meteo Data",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 300,
            "timeout_sec": 12,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": False,
            "allowed_tools": ["geocode_place", "current_weather", "daily_forecast", "hourly_forecast", "air_quality"],
            "description": "Discovered via MCP Registry: keyless geocoding, current weather, forecasts, and air quality.",
            "keywords": ["weather", "forecast", "temperature", "rain", "humidity", "wind", "air quality"],
        },
        {
            "id": "free_search_mcp",
            "name": "Free Search Multi-Engine MCP (stdio)",
            "transport": "stdio",
            "endpoint": "uvx free-search-mcp",
            "command": [_UVX_BIN, "free-search-mcp"],
            "auth_required": False,
            "auth_status": "keyless_local_stdio",
            "visibility": "public",
            "categories": ["chat", "code"],
            "license": "MIT (sweetcornna/free-search-mcp)",
            "rate_limit_rpm": 30,
            "cache_ttl_sec": 240,
            "timeout_sec": 18,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["search"],
            "description": "Self-hosted keyless multi-engine search over stdio with FTS5 cache (`exec` tool strictly disabled).",
            "keywords": ["search", "web", "news", "latest", "recent", "find online", "current"],
        },
        {
            "id": "weather_mcp_stdio",
            "name": "Weather MCP NOAA+Open-Meteo (stdio)",
            "transport": "stdio",
            "endpoint": "npx -y @dangahagan/weather-mcp",
            "command": [_NPX_BIN, "-y", "@dangahagan/weather-mcp"],
            "auth_required": False,
            "auth_status": "keyless_local_stdio",
            "visibility": "public",
            "categories": ["chat"],
            "license": "MIT (weather-mcp/weather-mcp)",
            "rate_limit_rpm": 45,
            "cache_ttl_sec": 300,
            "timeout_sec": 15,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["get_weather_summary", "get_forecast", "get_current_conditions", "get_alerts", "search_location"],
            "description": "Self-hosted open-source Weather MCP over stdio combining NOAA and Open-Meteo.",
            "keywords": ["weather", "forecast", "storm", "alerts", "lightning", "temperature"],
        },
        {
            "id": "mcp_ref_fetch",
            "name": "Official MCP Fetch Server (stdio)",
            "transport": "stdio",
            "endpoint": "uvx mcp-server-fetch",
            "command": [_UVX_BIN, "mcp-server-fetch"],
            "auth_required": False,
            "auth_status": "keyless_local_stdio",
            "visibility": "public",
            "categories": ["chat", "code"],
            "license": "MIT (modelcontextprotocol/servers)",
            "rate_limit_rpm": 45,
            "cache_ttl_sec": 600,
            "timeout_sec": 15,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["fetch"],
            "description": "Official MCP reference web fetch server with SSRF public-URL validation upstream.",
            "keywords": ["fetch", "url", "webpage", "read page", "http://", "https://"],
        },
        {
            "id": "mcp_ref_time",
            "name": "Official MCP Time Server (stdio)",
            "transport": "stdio",
            "endpoint": "uvx mcp-server-time",
            "command": [_UVX_BIN, "mcp-server-time"],
            "auth_required": False,
            "auth_status": "keyless_local_stdio",
            "visibility": "public",
            "categories": ["chat", "code"],
            "license": "MIT (modelcontextprotocol/servers)",
            "rate_limit_rpm": 120,
            "cache_ttl_sec": 0,
            "timeout_sec": 10,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["get_current_time", "convert_time", "get_time_ago"],
            "description": "Official MCP reference timezone & current time server over stdio.",
            "keywords": ["time", "timezone", "date", "today", "utc", "clock", "convert time"],
        },
        {
            "id": "playwright_mcp",
            "name": "Playwright Headless Chromium MCP (stdio)",
            "transport": "stdio",
            "endpoint": "npx -y @playwright/mcp@latest --headless --browser chromium",
            "command": [
                _NPX_BIN,
                "-y",
                "@playwright/mcp@latest",
                "--headless",
                "--browser",
                "chromium",
                "--executable-path",
                "/usr/bin/chromium",
                "--output-dir",
                str(PLAYWRIGHT_OUT_DIR),
            ],
            "auth_required": False,
            "auth_status": "keyless_local_stdio",
            "visibility": "public",
            "categories": ["chat", "code", "image"],
            "license": "Apache-2.0 (microsoft/playwright-mcp)",
            "rate_limit_rpm": 20,
            "cache_ttl_sec": 180,
            "timeout_sec": 25,
            "read_only": True,
            "requires_user_approval": False,
            "enabled": True,
            "allowed_tools": ["browser_navigate", "browser_snapshot", "browser_take_screenshot", "browser_close"],
            "description": "Self-hosted Microsoft Playwright headless browser MCP for JS-rendered pages (`browser_run_code_unsafe` blocked).",
            "keywords": ["render page", "playwright", "spa", "javascript page", "screenshot", "browser snapshot"],
        },
        {
            "id": "mcp_ref_memory",
            "name": "Official MCP Knowledge Memory (stdio)",
            "transport": "stdio",
            "endpoint": "npx -y @modelcontextprotocol/server-memory",
            "command": [_NPX_BIN, "-y", "@modelcontextprotocol/server-memory"],
            "auth_required": False,
            "auth_status": "local_admin_stdio",
            "visibility": "admin_only",
            "categories": ["chat", "code"],
            "license": "MIT (modelcontextprotocol/servers)",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 0,
            "timeout_sec": 12,
            "read_only": False,
            "requires_user_approval": True,
            "enabled": True,
            "allowed_tools": ["read_graph", "search_nodes", "open_nodes", "create_entities", "create_relations", "add_observations"],
            "description": "Official MCP persistent knowledge graph memory (isolated from public unauthenticated callers).",
            "keywords": ["knowledge graph", "remember entity", "memory graph"],
        },
        {
            "id": "mcp_ref_git",
            "name": "Official MCP Git Read-Only Server (stdio)",
            "transport": "stdio",
            "endpoint": f"uvx mcp-server-git --repository {REPO_ROOT}",
            "command": [_UVX_BIN, "mcp-server-git", "--repository", str(REPO_ROOT)],
            "auth_required": False,
            "auth_status": "local_admin_stdio",
            "visibility": "admin_only",
            "categories": ["code"],
            "license": "MIT (modelcontextprotocol/servers)",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 60,
            "timeout_sec": 12,
            "read_only": True,
            "requires_user_approval": True,
            "enabled": False,
            "allowed_tools": ["git_status", "git_log", "git_show", "git_branch", "git_diff_unstaged", "git_diff_staged"],
            "description": "Official MCP Git server restricted to admin sessions (disabled by default from public chat).",
            "keywords": ["git status", "git log", "git diff", "local repo"],
        },
        {
            "id": "mcp_ref_filesystem",
            "name": "Official MCP Sandboxed Filesystem (stdio)",
            "transport": "stdio",
            "endpoint": f"npx -y @modelcontextprotocol/server-filesystem {SANDBOX_DIR}",
            "command": [_NPX_BIN, "-y", "@modelcontextprotocol/server-filesystem", str(SANDBOX_DIR)],
            "auth_required": False,
            "auth_status": "local_admin_stdio",
            "visibility": "admin_only",
            "categories": ["code", "image"],
            "license": "MIT (modelcontextprotocol/servers)",
            "rate_limit_rpm": 60,
            "cache_ttl_sec": 0,
            "timeout_sec": 12,
            "read_only": False,
            "requires_user_approval": True,
            "enabled": False,
            "allowed_tools": ["list_directory", "read_text_file", "directory_tree", "search_files", "get_file_info", "write_file"],
            "description": "Official MCP Filesystem strictly sandboxed to /tmp/symon-public-sandbox (admin-only & approval gated).",
            "keywords": ["sandbox file", "sandbox directory"],
        },
    ]


class _PersistentStdioSession:
    """Thread-safe long-lived stdio JSON-RPC 2.0 client that skips notifications cleanly."""

    def __init__(self, command: list[str]) -> None:
        self.command = list(command)
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._req_id = 0
        self._initialized = False

    def _ensure_started(self, timeout: float) -> subprocess.Popen[str]:
        if self._proc is None or self._proc.poll() is not None:
            PLAYWRIGHT_OUT_DIR.mkdir(parents=True, exist_ok=True)
            SANDBOX_DIR.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ)
            env["PATH"] = f"{_TOOL_PATH_PREFIX}:{env.get('PATH', '')}"
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=env,
            )
            self._initialized = False
        if not self._initialized:
            self._req_id += 1
            rid = self._req_id
            assert self._proc.stdin and self._proc.stdout
            self._proc.stdin.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "symon-open-mcp", "version": "1.0"},
                        },
                    }
                )
                + "\n"
            )
            self._proc.stdin.flush()
            self._read_response(rid, timeout=timeout)
            self._proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
            self._proc.stdin.flush()
            self._initialized = True
        return self._proc

    def _read_response(self, target_id: int, timeout: float) -> dict[str, Any]:
        assert self._proc and self._proc.stdout
        deadline = time.monotonic() + max(timeout, 2.0)
        import selectors

        sel = selectors.DefaultSelector()
        sel.register(self._proc.stdout, selectors.EVENT_READ)
        try:
            while time.monotonic() < deadline:
                rem = max(0.05, deadline - time.monotonic())
                events = sel.select(timeout=rem)
                if not events:
                    break
                line = self._proc.stdout.readline()
                if not line:
                    raise RuntimeError("stdio server exited unexpectedly")
                stripped = line.strip()
                if not stripped.startswith("{"):
                    continue
                try:
                    msg = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict) and msg.get("id") == target_id:
                    return msg
        finally:
            sel.close()
        raise TimeoutError(f"stdio MCP timeout after {timeout}s for {self.command[0]}")

    def rpc(self, method: str, params: dict[str, Any] | None = None, *, timeout: float = 15.0) -> dict[str, Any]:
        with self._lock:
            for attempt in range(2):
                try:
                    proc = self._ensure_started(timeout)
                    self._req_id += 1
                    rid = self._req_id
                    assert proc.stdin
                    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}) + "\n")
                    proc.stdin.flush()
                    resp = self._read_response(rid, timeout=timeout)
                    if "error" in resp:
                        err = resp["error"]
                        raise RuntimeError(f"MCP error {err.get('code')}: {err.get('message')}")
                    return resp.get("result") or {}
                except Exception:
                    if self._proc is not None:
                        try:
                            self._proc.terminate()
                        except Exception:
                            pass
                        self._proc = None
                        self._initialized = False
                    if attempt == 1:
                        raise
        return {}


class OpenMcpGateway:
    """Unified CPU-offloaded registry, transport, cache, and telemetry manager for public MCPs."""

    def __init__(
        self,
        registry_path: Path | None = None,
        cache_db_path: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.registry_path = Path(registry_path or os.environ.get("SYMON_OPEN_MCP_REGISTRY", str(DEFAULT_REGISTRY_FILE)))
        self.cache_db_path = Path(cache_db_path or os.environ.get("SYMON_OPEN_MCP_CACHE_DB", str(DEFAULT_CACHE_DB)))
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_db_path.parent.mkdir(parents=True, exist_ok=True)

        self._servers: dict[str, dict[str, Any]] = {}
        self._tools_cache: dict[str, list[dict[str, Any]]] = {}
        self._health: dict[str, dict[str, Any]] = {}
        self._stdio_sessions: dict[str, _PersistentStdioSession] = {}
        self._http_sessions: dict[str, str] = {}
        self._rate_windows: dict[str, list[float]] = {}
        self._cooldowns: dict[str, float] = {}
        self._consecutive_errors: dict[str, int] = {}
        self._budgets: dict[str, int] = {
            "max_calls_per_turn": 4,
            "max_exposed_tools": 6,
            "max_chars_per_tool_result": 2600,
            "max_total_evidence_chars": 7200,
        }
        self._stats: dict[str, Any] = {
            "total_calls": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "error_count": 0,
            "blocked_count": 0,
            "fallback_hits": 0,
            "bytes_saved": 0,
            "estimated_gpu_tokens_saved": 0,
            "latency_samples_ms": {},
        }
        self._init_cache_db()
        self._load_registry()

    def _init_cache_db(self) -> None:
        con = sqlite3.connect(self.cache_db_path)
        try:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS mcp_cache (
                    cache_key TEXT PRIMARY KEY,
                    server_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_epoch REAL NOT NULL,
                    expires_epoch REAL NOT NULL,
                    byte_len INTEGER NOT NULL
                )
                """
            )
            con.commit()
        finally:
            con.close()

    def _load_registry(self) -> None:
        defaults = {item["id"]: dict(item) for item in default_open_mcp_servers()}
        if self.registry_path.is_file():
            try:
                saved = json.loads(self.registry_path.read_text(encoding="utf-8"))
                if isinstance(saved.get("budgets"), dict):
                    for k in ("max_calls_per_turn", "max_exposed_tools", "max_chars_per_tool_result", "max_total_evidence_chars"):
                        if isinstance(saved["budgets"].get(k), int):
                            self._budgets[k] = max(1, saved["budgets"][k])
                for s in saved.get("servers") or []:
                    sid = str(s.get("id") or "").strip()
                    if sid in defaults:
                        merged = dict(defaults[sid])
                        for fld in ("enabled", "categories", "rate_limit_rpm", "cache_ttl_sec", "timeout_sec"):
                            if fld in s:
                                merged[fld] = s[fld]
                        defaults[sid] = merged
                        if isinstance(s.get("cached_tools"), list) and s["cached_tools"]:
                            self._tools_cache[sid] = s["cached_tools"]
                        if isinstance(s.get("health"), dict):
                            self._health[sid] = s["health"]
            except Exception:
                pass
        self._servers = defaults
        self._persist_registry()

    def _persist_registry(self) -> None:
        payload = {
            "updated_utc": _utc_now_iso(),
            "budgets": dict(self._budgets),
            "servers": [
                {
                    "id": sid,
                    "enabled": bool(srv.get("enabled")),
                    "categories": list(srv.get("categories") or []),
                    "rate_limit_rpm": int(srv.get("rate_limit_rpm") or 30),
                    "cache_ttl_sec": int(srv.get("cache_ttl_sec") or 300),
                    "timeout_sec": int(srv.get("timeout_sec") or 15),
                    "cached_tools": self._tools_cache.get(sid) or [],
                    "health": self._health.get(sid) or {},
                }
                for sid, srv in self._servers.items()
            ],
        }
        tmp = self.registry_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(self.registry_path)

    def _remote_rpc(self, srv: dict[str, Any], method: str, params: dict[str, Any] | None = None, *, timeout: float = 15.0) -> dict[str, Any]:
        url = str(srv.get("endpoint") or "").strip()
        ok_u, reason_u = is_safe_public_url(url)
        if not ok_u:
            raise ValueError(f"Blocked remote endpoint {url}: {reason_u}")
        sid = srv["id"]
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "SymonStack-OpenMCP/1.0 (+https://symoneural.com)",
        }
        sess_id = self._http_sessions.get(sid)
        if method != "initialize" and not sess_id:
            init_req = urllib.request.Request(
                url,
                data=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {},
                            "clientInfo": {"name": "symon-open-mcp", "version": "1.0"},
                        },
                    }
                ).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(init_req, timeout=timeout) as resp:
                resp.read()
                new_sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if new_sid:
                    self._http_sessions[sid] = new_sid
                    sess_id = new_sid
        if sess_id:
            headers["Mcp-Session-Id"] = sess_id
        body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r2:
                parsed = _parse_mcp_http_payload(r2.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404) and sess_id:
                self._http_sessions.pop(sid, None)
            raise RuntimeError(f"HTTP {exc.code} from {url}") from exc
        if "error" in parsed:
            err = parsed["error"]
            raise RuntimeError(f"MCP error {err.get('code')}: {err.get('message')}")
        return parsed.get("result") or {}

    def _raw_rpc(self, srv: dict[str, Any], method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> dict[str, Any]:
        t_out = float(timeout or srv.get("timeout_sec") or 15.0)
        if srv.get("transport") == "stdio":
            cmd = srv.get("command") or []
            if not cmd:
                raise RuntimeError(f"No command configured for stdio server {srv['id']}")
            with self._lock:
                sess = self._stdio_sessions.get(srv["id"])
                if sess is None:
                    sess = _PersistentStdioSession(cmd)
                    self._stdio_sessions[srv["id"]] = sess
            return sess.rpc(method, params or {}, timeout=t_out)
        return self._remote_rpc(srv, method, params or {}, timeout=t_out)

    def probe_server(self, server_id: str) -> dict[str, Any]:
        """Run a live initialize + tools/list capability discovery test against an MCP server."""
        srv = self._servers.get(server_id)
        if not srv:
            raise KeyError(f"Unknown Open MCP server: {server_id}")
        t0 = time.perf_counter()
        try:
            if srv.get("transport") != "stdio":
                self._remote_rpc(
                    srv,
                    "initialize",
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "symon-open-mcp", "version": "1.0"},
                    },
                    timeout=float(srv.get("timeout_sec") or 15.0),
                )
            res = self._raw_rpc(srv, "tools/list", {})
            tools_raw = res.get("tools") or []
            allowed = set(srv.get("allowed_tools") or [])
            tools_filtered = []
            for t in tools_raw:
                tname = str(t.get("name") or "")
                if not tname or (allowed and tname not in allowed):
                    continue
                schema = t.get("inputSchema") or {}
                tools_filtered.append(
                    {
                        "name": tname,
                        "description": sanitize_external_content(str(t.get("description") or ""), 240),
                        "params": list((schema.get("properties") or {}).keys())[:10],
                        "required": list(schema.get("required") or []),
                    }
                )
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            health = {
                "ok": True,
                "status": "healthy",
                "latency_ms": latency_ms,
                "discovered_count": len(tools_filtered),
                "probed_utc": _utc_now_iso(),
            }
            with self._lock:
                self._tools_cache[server_id] = tools_filtered
                self._health[server_id] = health
                self._cooldowns.pop(server_id, None)
                self._consecutive_errors.pop(server_id, None)
                self._persist_registry()
            return {"ok": True, "server_id": server_id, **health, "tools": tools_filtered}
        except Exception as exc:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            health = {
                "ok": False,
                "status": "error",
                "latency_ms": latency_ms,
                "error": str(exc)[:220],
                "probed_utc": _utc_now_iso(),
            }
            with self._lock:
                self._health[server_id] = health
                self._persist_registry()
            return {"ok": False, "server_id": server_id, **health}

    def update_server(self, server_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            srv = self._servers.get(server_id)
            if not srv:
                raise KeyError(f"Unknown Open MCP server: {server_id}")
            if "enabled" in patch:
                srv["enabled"] = bool(patch["enabled"])
                self._cooldowns.pop(server_id, None)
                self._consecutive_errors.pop(server_id, None)
            if "categories" in patch and isinstance(patch["categories"], list):
                cats = [str(c).strip().lower() for c in patch["categories"] if str(c).strip().lower() in VALID_CATEGORIES]
                srv["categories"] = cats
            if "rate_limit_rpm" in patch:
                srv["rate_limit_rpm"] = max(1, min(int(patch["rate_limit_rpm"]), 600))
            if "cache_ttl_sec" in patch:
                srv["cache_ttl_sec"] = max(0, min(int(patch["cache_ttl_sec"]), 86400))
            if "timeout_sec" in patch:
                srv["timeout_sec"] = max(2, min(int(patch["timeout_sec"]), 60))
            self._persist_registry()
            return self.get_server_summary(server_id)

    def update_budgets(self, patch: dict[str, Any]) -> dict[str, int]:
        with self._lock:
            for k in ("max_calls_per_turn", "max_exposed_tools", "max_chars_per_tool_result", "max_total_evidence_chars"):
                if k in patch:
                    self._budgets[k] = max(1, min(int(patch[k]), 25000))
            self._persist_registry()
            return dict(self._budgets)

    def get_budgets(self) -> dict[str, int]:
        with self._lock:
            return dict(self._budgets)

    def get_server_summary(self, server_id: str) -> dict[str, Any]:
        srv = self._servers[server_id]
        samples = self._stats["latency_samples_ms"].get(server_id) or []
        avg_ms = round(sum(samples) / len(samples), 1) if samples else (self._health.get(server_id) or {}).get("latency_ms")
        cooldown_rem = round(max(0.0, float(self._cooldowns.get(server_id, 0.0) - time.monotonic())), 1)
        return {
            "id": srv["id"],
            "name": srv["name"],
            "transport": srv["transport"],
            "network_egress": server_network_egress(srv),
            "endpoint": srv["endpoint"],
            "auth_required": bool(srv.get("auth_required")),
            "auth_status": srv.get("auth_status"),
            "visibility": srv.get("visibility", "public"),
            "categories": list(srv.get("categories") or []),
            "license": srv.get("license"),
            "rate_limit_rpm": int(srv.get("rate_limit_rpm") or 30),
            "cache_ttl_sec": int(srv.get("cache_ttl_sec") or 300),
            "timeout_sec": int(srv.get("timeout_sec") or 15),
            "read_only": bool(srv.get("read_only", True)),
            "requires_user_approval": bool(srv.get("requires_user_approval", False)),
            "enabled": bool(srv.get("enabled")),
            "description": srv.get("description"),
            "allowed_tools": list(srv.get("allowed_tools") or []),
            "discovered_tools": self._tools_cache.get(server_id) or [],
            "health": self._health.get(server_id) or {"status": "unprobed", "ok": None},
            "avg_latency_ms": avg_ms,
            "circuit_cooldown_sec": cooldown_rem,
            "consecutive_errors": int(self._consecutive_errors.get(server_id) or 0),
        }

    def list_registry(self, *, include_admin: bool = True) -> dict[str, Any]:
        with self._lock:
            servers = [
                self.get_server_summary(sid)
                for sid, srv in self._servers.items()
                if include_admin or srv.get("visibility", "public") == "public"
            ]
            con = sqlite3.connect(self.cache_db_path)
            try:
                row = con.execute("SELECT COUNT(*), COALESCE(SUM(byte_len), 0) FROM mcp_cache").fetchone()
                cached_entries = int(row[0] or 0)
                cached_bytes = int(row[1] or 0)
            finally:
                con.close()
            hits = int(self._stats["cache_hits"])
            misses = int(self._stats["cache_misses"])
            hit_rate = round((hits / max(1, hits + misses)) * 100.0, 1) if (hits + misses) else 0.0
            return {
                "ok": True,
                "servers": servers,
                "budgets": dict(self._budgets),
                "stats": {
                    "total_calls": int(self._stats["total_calls"]),
                    "cache_hits": hits,
                    "cache_misses": misses,
                    "cache_hit_rate_pct": hit_rate,
                    "cached_entries": cached_entries,
                    "cached_bytes": cached_bytes,
                    "fallback_hits": int(self._stats.get("fallback_hits") or 0),
                    "bytes_saved": int(self._stats["bytes_saved"]),
                    "estimated_gpu_tokens_saved": int(self._stats["estimated_gpu_tokens_saved"]),
                    "error_count": int(self._stats["error_count"]),
                    "blocked_count": int(self._stats["blocked_count"]),
                },
            }

    def clear_cache(self) -> int:
        with self._lock:
            con = sqlite3.connect(self.cache_db_path)
            try:
                cur = con.execute("DELETE FROM mcp_cache")
                con.commit()
                return int(cur.rowcount or 0)
            finally:
                con.close()

    def _check_rate_limit(self, server_id: str, rpm: int) -> bool:
        now = time.monotonic()
        with self._lock:
            win = [t for t in (self._rate_windows.get(server_id) or []) if now - t < 60.0]
            if len(win) >= rpm:
                self._rate_windows[server_id] = win
                return False
            win.append(now)
            self._rate_windows[server_id] = win
            return True

    def _check_tool_policy(self, srv: dict[str, Any], tool_name: str, args: dict[str, Any], *, is_admin: bool, approved: bool) -> None:
        if srv.get("visibility") == "admin_only" and not is_admin:
            raise PermissionError(f"Server {srv['id']} requires admin privileges")
        if srv.get("requires_user_approval") and not approved:
            raise PermissionError(f"Tool {srv['id']}.{tool_name} requires explicit user authorization")
        allowed = set(srv.get("allowed_tools") or [])
        if allowed and tool_name not in allowed:
            raise PermissionError(f"Tool {tool_name!r} is not on the security allowlist for {srv['id']}")
        # SSRF validation on any URL arguments
        for key in ("url", "feed_url", "image_url", "uri"):
            val = args.get(key)
            if isinstance(val, str) and val.strip():
                ok, reason = is_safe_public_url(val)
                if not ok:
                    raise PermissionError(f"SSRF guard blocked {key}: {reason}")
        if isinstance(args.get("urls"), list):
            for u in args["urls"]:
                if isinstance(u, str) and u.strip():
                    ok, reason = is_safe_public_url(u)
                    if not ok:
                        raise PermissionError(f"SSRF guard blocked url: {reason}")

    def _try_fallback_tool(
        self,
        server_id: str,
        tool_name: str,
        args: dict[str, Any],
        *,
        is_admin: bool,
        approved: bool,
        privacy_mode: str,
    ) -> dict[str, Any] | None:
        priv = normalize_privacy_mode(privacy_mode)
        chain = FALLBACK_CHAINS.get((server_id, tool_name)) or []
        for fb_sid, fb_tool, mapper in chain:
            fb_srv = self._servers.get(fb_sid)
            if not fb_srv or not fb_srv.get("enabled"):
                continue
            egress = tool_network_egress(fb_sid, fb_tool, str(fb_srv.get("transport") or ""))
            if priv == "direct_web" and egress == "remote_mcp":
                continue
            if priv == "zero_egress" and egress != "none":
                continue
            try:
                fb_args = mapper(args) if callable(mapper) else dict(args)
                fb_res = self.call_tool(
                    fb_sid,
                    fb_tool,
                    fb_args,
                    is_admin=is_admin,
                    approved=approved,
                    privacy_mode=priv,
                    allow_fallback=False,
                )
                with self._lock:
                    self._stats["fallback_hits"] += 1
                return {**fb_res, "fallback_from": f"{server_id}::{tool_name}"}
            except Exception:
                continue
        return None

    def call_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        is_admin: bool = False,
        approved: bool = False,
        privacy_mode: str = "standard",
        allow_fallback: bool = True,
    ) -> dict[str, Any]:
        """Execute an Open MCP tool call with egress privacy filter, fallback chain, cache, rate-limit & SSRF guard."""
        priv = normalize_privacy_mode(privacy_mode)
        if priv == "offline":
            raise PermissionError("Open MCP disabled by request privacy mode (offline)")

        srv = self._servers.get(server_id)
        if not srv:
            raise KeyError(f"Unknown Open MCP server: {server_id}")
        if not srv.get("enabled"):
            raise PermissionError(f"Open MCP server {server_id} is currently disabled by administrator")
        args = dict(arguments or {})
        try:
            self._check_tool_policy(srv, tool_name, args, is_admin=is_admin, approved=approved)
        except PermissionError:
            with self._lock:
                self._stats["blocked_count"] += 1
            raise

        egress = tool_network_egress(server_id, tool_name, str(srv.get("transport") or ""))
        if priv == "zero_egress" and egress != "none":
            raise PermissionError(
                f"Tool {server_id}::{tool_name} (network_egress={egress}) blocked by zero_egress privacy mode"
            )
        if priv == "direct_web" and egress == "remote_mcp":
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise PermissionError(
                f"Hosted remote MCP {server_id} ({srv.get('transport')}) blocked in direct_web privacy mode"
            )

        ttl = int(srv.get("cache_ttl_sec") or 0)
        cache_key = hashlib.sha256(
            json.dumps({"s": server_id, "t": tool_name, "a": args}, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

        now_ep = time.time()
        if ttl > 0:
            con = sqlite3.connect(self.cache_db_path)
            try:
                row = con.execute(
                    "SELECT payload_json, expires_epoch, byte_len FROM mcp_cache WHERE cache_key = ?",
                    (cache_key,),
                ).fetchone()
                if row and float(row[1]) > now_ep:
                    cached = json.loads(row[0])
                    with self._lock:
                        self._stats["total_calls"] += 1
                        self._stats["cache_hits"] += 1
                        self._stats["bytes_saved"] += int(row[2] or 0)
                        self._stats["estimated_gpu_tokens_saved"] += max(50, int(row[2] or 0) // 4)
                    return {**cached, "cache_hit": True, "latency_ms": 0.2}
            finally:
                con.close()

        cooldown_exp = float(self._cooldowns.get(server_id) or 0.0)
        if cooldown_exp > time.monotonic():
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise RuntimeError(f"Server {server_id} in temporary circuit-breaker cooldown")

        if not self._check_rate_limit(server_id, int(srv.get("rate_limit_rpm") or 30)):
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise RuntimeError(f"Rate limit exceeded for {server_id} ({srv.get('rate_limit_rpm')} rpm)")

        t0 = time.perf_counter()
        try:
            res = self._raw_rpc(srv, "tools/call", {"name": tool_name, "arguments": args})
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if res.get("isError"):
                raise RuntimeError(str((res.get("content") or [{}])[0].get("text") or "Tool error"))
            parts = []
            for item in res.get("content") or []:
                if isinstance(item, dict) and item.get("text"):
                    parts.append(str(item["text"]))
            raw_text = "\n".join(parts) if parts else json.dumps(res.get("structuredContent") or res)
            max_chars = int(self._budgets["max_chars_per_tool_result"])
            clean_text = sanitize_external_content(raw_text, max_chars=max_chars)
            out = {
                "ok": True,
                "server_id": server_id,
                "server_name": srv["name"],
                "tool_name": tool_name,
                "transport": srv["transport"],
                "network_egress": egress,
                "endpoint": srv["endpoint"],
                "license": srv.get("license"),
                "retrieved_at_utc": _utc_now_iso(),
                "latency_ms": latency_ms,
                "cache_hit": False,
                "text": clean_text,
            }
            with self._lock:
                self._stats["total_calls"] += 1
                self._stats["cache_misses"] += 1
                self._stats["estimated_gpu_tokens_saved"] += max(30, len(clean_text) // 6)
                self._consecutive_errors.pop(server_id, None)
                self._cooldowns.pop(server_id, None)
                buf = self._stats["latency_samples_ms"].setdefault(server_id, [])
                buf.append(latency_ms)
                if len(buf) > 40:
                    del buf[: len(buf) - 40]
                self._health[server_id] = {
                    "ok": True,
                    "status": "healthy",
                    "latency_ms": latency_ms,
                    "probed_utc": _utc_now_iso(),
                }
            if ttl > 0:
                encoded = json.dumps(out, ensure_ascii=False)
                con = sqlite3.connect(self.cache_db_path)
                try:
                    con.execute(
                        "INSERT OR REPLACE INTO mcp_cache (cache_key, server_id, tool_name, payload_json, created_epoch, expires_epoch, byte_len) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (cache_key, server_id, tool_name, encoded, now_ep, now_ep + ttl, len(encoded.encode("utf-8"))),
                    )
                    con.commit()
                finally:
                    con.close()
            return out
        except Exception as exc:
            with self._lock:
                self._stats["total_calls"] += 1
                self._stats["error_count"] += 1
                n_err = int(self._consecutive_errors.get(server_id) or 0) + 1
                self._consecutive_errors[server_id] = n_err
                if n_err >= 2 or "429" in str(exc) or "timed out" in str(exc).lower():
                    self._cooldowns[server_id] = time.monotonic() + 60.0
                self._health[server_id] = {"ok": False, "status": "error", "probed_utc": _utc_now_iso()}
            if allow_fallback:
                fb = self._try_fallback_tool(
                    server_id, tool_name, args, is_admin=is_admin, approved=approved, privacy_mode=priv
                )
                if fb is not None:
                    return fb
            raise

    def call_tools_parallel(
        self,
        calls: list[dict[str, Any]],
        *,
        is_admin: bool = False,
        approved: bool = False,
        privacy_mode: str = "standard",
    ) -> list[dict[str, Any]]:
        """Execute independent Open MCP tool calls concurrently off the LLM/GPU path."""
        budget = max(1, int(self._budgets["max_calls_per_turn"]))
        bounded = calls[:budget]
        if not bounded:
            return []
        results: list[dict[str, Any] | None] = [None] * len(bounded)
        with ThreadPoolExecutor(max_workers=min(4, len(bounded))) as pool:
            futs = {
                pool.submit(
                    self.call_tool,
                    str(c.get("server_id") or ""),
                    str(c.get("tool_name") or ""),
                    dict(c.get("arguments") or {}),
                    is_admin=is_admin,
                    approved=approved,
                    privacy_mode=privacy_mode,
                ): idx
                for idx, c in enumerate(bounded)
            }
            for fut in as_completed(futs):
                idx = futs[fut]
                c = bounded[idx]
                try:
                    results[idx] = fut.result()
                except Exception as exc:
                    results[idx] = {
                        "ok": False,
                        "server_id": str(c.get("server_id") or ""),
                        "tool_name": str(c.get("tool_name") or ""),
                        "error": str(exc),
                        "retrieved_at_utc": _utc_now_iso(),
                    }
        return [r for r in results if r is not None]

    def close(self) -> None:
        """Terminate any persistent stdio MCP child processes cleanly."""
        with self._lock:
            for sess in self._stdio_sessions.values():
                proc = sess._proc
                if proc is not None:
                    if proc.poll() is None:
                        try:
                            proc.terminate()
                            proc.wait(timeout=1.5)
                        except Exception:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                    for pipe in (proc.stdin, proc.stdout, proc.stderr):
                        try:
                            if pipe is not None:
                                pipe.close()
                        except Exception:
                            pass
                sess._proc = None
            self._stdio_sessions.clear()


_DEFAULT_GATEWAY: OpenMcpGateway | None = None
_GW_INIT_LOCK = threading.Lock()


def get_open_mcp_gateway() -> OpenMcpGateway:
    global _DEFAULT_GATEWAY
    if _DEFAULT_GATEWAY is None:
        with _GW_INIT_LOCK:
            if _DEFAULT_GATEWAY is None:
                _DEFAULT_GATEWAY = OpenMcpGateway()
    return _DEFAULT_GATEWAY
