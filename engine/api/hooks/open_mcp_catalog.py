"""Static Open MCP server definitions, fallback chains, and persistent stdio JSON-RPC client."""
from __future__ import annotations

import json
import os
import selectors
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
SANDBOX_DIR = Path("/tmp/symon-public-sandbox")
PLAYWRIGHT_OUT_DIR = Path("/tmp/symon-playwright-out")

_TOOL_PATH_PREFIX = "/home/google/.local/bin:/usr/local/n/versions/node/24.19.0/bin:/usr/local/bin:/usr/bin:/bin"
_NPX_BIN = "/home/google/.local/bin/npx"
if not Path(_NPX_BIN).is_file():
    _NPX_BIN = "/usr/local/n/versions/node/24.19.0/bin/npx"
if not Path(_NPX_BIN).is_file():
    _NPX_BIN = "npx"
_UVX_BIN = "/home/google/.local/bin/uvx"
if not Path(_UVX_BIN).is_file():
    _UVX_BIN = "uvx"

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


class PersistentStdioSession:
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
