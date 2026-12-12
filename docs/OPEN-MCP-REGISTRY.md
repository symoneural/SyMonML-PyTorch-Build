# SyMoNeuRaL Open MCP & Internet Intelligence Registry

Verified keyless public remote MCP servers, self-hosted `stdio` MCP servers, and CPU-offloaded public adapters integrated with **Symon 27B (`Qwen/Qwen3.8-27B IQ4_XS`)** via [open_mcp_gateway.py](file:///home/google/SymonStack/engine/api/hooks/open_mcp_gateway.py) and [open_mcp_orchestrator.py](file:///home/google/SymonStack/engine/api/hooks/open_mcp_orchestrator.py).

- **Verified Probe Date:** `2026-12-12T10:26:19Z` ([mcp_e2e_benchmark.json](file:///home/google/SymonStack/training/symon-27b/mcp_e2e_benchmark.json))
- **Operational Score:** **22 / 22** servers probed healthy via MCP `initialize` + `tools/list` + live tool execution (`0` failures)
- **Central Control Policy:** `User Request -> Symon 27B Tool Selection (<=6 Top-K schemas) -> Parallel CPU Gateway (SSRF + Cache + Sanitize) -> Symon 27B Validation & Synthesis -> Response`
- **Access Separation:** All unauthenticated `public` tools run strictly read-only on public URLs; private/local tools (`mcp_ref_memory`, `mcp_ref_git`, `mcp_ref_filesystem`) are isolated as `admin_only` with explicit approval gating (`requires_user_approval: true`). Private user connectors (`kalshi_mcp`, `xweather_mcp`) remain strictly separated in `connector_hook.py`.

---

## 1. Complete Verified MCP Server Registry (22 Servers)

| Server ID | Server Name | Endpoint / Command | Capabilities & Tools | Transport | Auth Status | License | Rate Limit & Cache TTL | Visibility | Verified Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `symon_public_intel` | SyMoNeuRaL Keyless Public Intel | `python3 bridges/mcp-inputs/symon-public-intel/stdio_server.py` | 19 tools: `public_web_search` (SearXNG/DDG), `web_fetch_extract` (HTML/`pdftotext`), `wiki_lookup`, `archive_openlibrary_search`, `rss_feed_read`, `gov_records_search`, `github_public_lookup`, `stackoverflow_search`, `package_registry_lookup`, `docs_engineering_search`, `cve_security_lookup`, `cpu_code_eval_sandbox`, `science_papers_search`, `realtime_earth_weather`, `macro_sec_edgar_lookup`, `public_media_search`, `media_metadata_inspect`, `svg_sigil_compose`, `media_toolchain_status` | `stdio` | Keyless public APIs | Apache-2.0 | 120 rpm · 900s | Public (`chat`, `code`, `image`) | **OK** (`41.4 ms`, 19 tools) |
| `exa_mcp` | Exa Public Web Search MCP | `https://mcp.exa.ai/mcp` | `web_search_exa`, `web_fetch_exa` | `streamable_http` (SSE) | Keyless no-auth tier | Exa Hosted Public MCP | 30 rpm · 300s | Public (`chat`, `code`, `image`) | **OK** (`827.2 ms`, 2 tools) |
| `deepwiki_mcp` | DeepWiki GitHub Intelligence MCP | `https://mcp.deepwiki.com/mcp` | `ask_wiki_question`, `read_wiki_contents`, `read_wiki_structure` | `streamable_http` (SSE) | Keyless | DeepWiki Public Read-Only | 40 rpm · 1800s | Public (`code`, `chat`) | **OK** (`1415.2 ms`, 3 tools) |
| `gitmcp_docs` | GitMCP Repository Docs MCP | `https://gitmcp.io/docs` | `match_common_libs_owner_repo_mapping`, `fetch_generic_documentation`, `search_generic_documentation`, `search_generic_code`, `fetch_generic_url_content` | `streamable_http` (SSE) | Keyless | Apache-2.0 (GitMCP Hosted) | 25 rpm · 1800s | Public (`code`) | **OK** (`31383.4 ms` cold, 5 tools) |
| `microsoft_learn_mcp` | Microsoft Learn Docs MCP | `https://learn.microsoft.com/api/mcp` | `microsoft_docs_search`, `microsoft_docs_fetch`, `microsoft_code_sample_search` | `streamable_http` (SSE) | Keyless | Microsoft Open Learn API | 60 rpm · 1800s | Public (`code`, `chat`) | **OK** (`781.7 ms`, 3 tools) |
| `huggingface_mcp` | Hugging Face Hub MCP | `https://huggingface.co/mcp` | `hub_repo_details`, `hf_fs` (read-only anonymous subset; `hf_whoami` excluded) | `streamable_http` (JSON) | Keyless public subset | Hugging Face Public MCP | 45 rpm · 1200s | Public (`code`, `chat`, `image`) | **OK** (`641.1 ms`, 2 tools) |
| `context7_mcp` | Context7 Library Docs MCP | `https://mcp.context7.com/mcp` | `resolve-library-id`, `query-docs` | `streamable_http` (SSE) | Keyless rate-limited anonymous tier | MIT (Upstash Hosted) | 30 rpm · 1800s | Public (`code`) | **OK** (`602.2 ms`, 2 tools) |
| `cloudflare_docs_mcp` | Cloudflare Docs MCP | `https://docs.mcp.cloudflare.com/mcp` | `search_cloudflare_documentation`, `migrate_pages_to_workers_guide` | `streamable_http` | Keyless | Cloudflare Open Docs | 60 rpm · 3600s | Public (`code`) | **OK** (`529.2 ms`, 2 tools) |
| `astro_docs_mcp` | Astro Docs MCP | `https://mcp.docs.astro.build/mcp` | `search_astro_docs` | `streamable_http` | Keyless | MIT (Official Astro) | 60 rpm · 3600s | Public (`code`) | **OK** (`613.2 ms`, 1 tool) |
| `svelte_docs_mcp` | Svelte 5 Docs & Autofixer MCP | `https://mcp.svelte.dev/mcp` | `get-documentation`, `list-sections`, `svelte-autofixer` | `streamable_http` | Keyless | MIT (Official Svelte) | 60 rpm · 3600s | Public (`code`) | **OK** (`746.2 ms`, 3 tools) |
| `arxiv_public_mcp` | arXiv Research MCP | `https://arxiv.caseyjhand.com/mcp` | `arxiv_search_papers`, `arxiv_get_metadata`, `arxiv_read_paper`, `arxiv_list_categories` | `streamable_http` | Keyless | MIT (`cyanheads/arxiv-mcp-server`) | 30 rpm · 1800s | Public (`chat`, `code`) | **OK** (`1113.9 ms`, 4 tools) |
| `wikipedia_public_mcp` | Wikipedia Public MCP | `https://wikipedia.caseyjhand.com/mcp` | `wikipedia_search_articles`, `wikipedia_get_summary`, `wikipedia_get_article`, `wikipedia_get_sections` | `streamable_http` | Keyless | MIT (`cyanheads/wikipedia-mcp-server`) | 40 rpm · 1800s | Public (`chat`) | **OK** (`1141.9 ms`, 4 tools) |
| `package_registry_mcp` | npm / PyPI / crates.io Packages MCP | `https://package.datakoot.com/mcp` | `package_info`, `package_versions`, `package_downloads`, `package_dependencies`, `package_health`, `package_search` | `streamable_http` | Keyless | Public Read-Only Registry | 45 rpm · 900s | Public (`code`) | **OK** (`618.8 ms`, 6 tools) |
| `weather_openmeteo_mcp` | Open-Meteo Public Weather MCP | `https://demo-weather.sidetrip.ai/mcp` | `geocode_place`, `current_weather`, `daily_forecast`, `hourly_forecast`, `air_quality` | `streamable_http` | Keyless | CC BY 4.0 Open-Meteo | 60 rpm · 300s | Public (`chat`) | **OK** (`1042.5 ms`, 5 tools) |
| `free_search_mcp` | Free Search Multi-Engine MCP | `uvx free-search-mcp` | `search` (`exec` strictly blocked by gateway allowlist) | `stdio` | Keyless local `stdio` | MIT (`sweetcornna/free-search-mcp`) | 30 rpm · 240s | Public (`chat`, `code`) | **OK** (`10.9 ms`, 1 allowed) |
| `weather_mcp_stdio` | Weather MCP NOAA+Open-Meteo | `npx -y @dangahagan/weather-mcp` | `get_weather_summary`, `get_forecast`, `get_current_conditions`, `get_alerts`, `search_location` | `stdio` | Keyless local `stdio` | MIT (`weather-mcp/weather-mcp`) | 45 rpm · 300s | Public (`chat`) | **OK** (`676.8 ms`, 5 tools) |
| `mcp_ref_fetch` | Official MCP Fetch Server | `uvx mcp-server-fetch` | `fetch` (guarded by upstream SSRF check) | `stdio` | Keyless local `stdio` | MIT (`modelcontextprotocol/servers`) | 45 rpm · 600s | Public (`chat`, `code`) | **OK** (`559.8 ms`, 1 tool) |
| `mcp_ref_time` | Official MCP Time Server | `uvx mcp-server-time` | `get_current_time`, `convert_time`, `get_time_ago` | `stdio` | Keyless local `stdio` | MIT (`modelcontextprotocol/servers`) | 120 rpm · 0s | Public (`chat`, `code`) | **OK** (`468.1 ms`, 3 tools) |
| `playwright_mcp` | Playwright Headless Chromium MCP | `npx -y @playwright/mcp@latest --headless --browser chromium` | `browser_navigate`, `browser_snapshot`, `browser_take_screenshot`, `browser_close` (`browser_run_code_unsafe` blocked; SSRF checked) | `stdio` | Keyless local `stdio` | Apache-2.0 (`microsoft/playwright-mcp`) | 20 rpm · 180s | Public (`chat`, `code`, `image`) | **OK** (`625.6 ms`, 4 allowed) |
| `mcp_ref_memory` | Official MCP Knowledge Memory | `npx -y @modelcontextprotocol/server-memory` | `read_graph`, `search_nodes`, `open_nodes`, `create_entities`, `create_relations`, `add_observations` | `stdio` | Admin-only & approval-gated | MIT (`modelcontextprotocol/servers`) | 60 rpm · 0s | Admin-only (`chat`, `code`) | **OK** (`547.6 ms`, 6 tools) |
| `mcp_ref_git` | Official MCP Git Read-Only Server | `uvx mcp-server-git --repository /home/google/SymonStack` | `git_status`, `git_log`, `git_show`, `git_branch`, `git_diff_unstaged`, `git_diff_staged` (disabled by default) | `stdio` | Admin-only & approval-gated | MIT (`modelcontextprotocol/servers`) | 60 rpm · 60s | Admin-only (`code`) | **OK** (`496.0 ms`, 6 tools) |
| `mcp_ref_filesystem` | Official MCP Sandboxed Filesystem | `npx -y @modelcontextprotocol/server-filesystem /tmp/symon-public-sandbox` | `read_text_file`, `write_file`, `list_directory`, `directory_tree`, `search_files`, `get_file_info` (disabled by default) | `stdio` | Admin-only & approval-gated | MIT (`modelcontextprotocol/servers`) | 60 rpm · 0s | Admin-only (`code`, `image`) | **OK** (`547.2 ms`, 6 tools) |

> **Candidate Screened & Excluded:** `mcp.agentapigate.ai/mcp` passed `initialize` and `tools/list` (`200`), then rejected `tools/call` with `401 Unauthorized` — excluded before activation per verification policy.

---

## 2. Public Upstream REST Coverage Inside `symon_public_intel` (`stdio`)

All verified keyless HTTP `200` on CPU (`160–650 ms` warm, cached in SQLite WAL, protected by `is_safe_public_url` DNS-level SSRF checks):

- **General Intelligence:** Wikipedia, Wikidata, Wiktionary, Internet Archive (`archive.org`), Open Library (`openlibrary.org`), RSS/Atom (`feedparser`), public web HTML (`BeautifulSoup`) & PDFs (`/usr/bin/pdftotext`), US Federal Register government records (`federalregister.gov`), optional self-hosted `SEARXNG_URL` / DuckDuckGo Instant Answer API.
- **Coding & Engineering:** GitHub public API, Stack Exchange / Stack Overflow v2.3, PyPI, npm, crates.io, Go module proxy, MDN Web Docs API, Debian manpages, PyTorch & NVIDIA CUDA doc indexes, NIST NVD CVE v2.0 + OSV.dev vulnerabilities, CPU-offloaded AST Math & Python syntax/JSON/OpenAPI validator.
- **Scientific & Real-Time:** arXiv Atom XML, Crossref DOIs, OpenAlex works, PubMed E-utilities, NOAA NWS forecasts, Open-Meteo, USGS real-time earthquakes, OpenStreetMap Nominatim geo, World Bank Indicators, US SEC EDGAR submissions.
- **Image & Multimedia:** Wikimedia Commons, Openverse, NASA Image Library (`images-api.nasa.gov`), Pillow EXIF/PNG metadata inspection, deterministic CPU SVG Sigil composer, local ImageMagick (`convert`/`magick`) + `ffmpeg`/`ffprobe` toolchain inspection paired with CUDA `SSD-1B-A1111`.

---

## 3. Live `Symon 27B` E2E Validation: MCP Disabled vs. MCP Enabled

Measured end-to-end through FastAPI `/v1/chat/completions` -> `symon-stdio` (`Symon-27B-IQ4_XS.gguf` on RTX 5070 Ti `14,842 / 16,303 MiB` VRAM, zero extra GPU VRAM used by MCP tools):

| Scenario | Interface | MCP OFF Result & Latency | MCP ON Tool(s) Invoked | MCP ON Result & Latency |
| :--- | :--- | :--- | :--- | :--- |
| `chat_arxiv_live` | `Chat` | `5418.5 ms` · static memory only | `arxiv_public_mcp::arxiv_search_papers` | `4564.1 ms` cold (`3984.7 ms` / `0.8 ms` CPU cached) · exact `arXiv:2305.14314v1` PDF & abstract URLs (`2/2` hits) |
| `code_package_cve_math` | `Code` | `919.3 ms` · refused (no live data) | Parallel CPU: `package_registry_lookup` + `cve_security_lookup` | `7923.0 ms` (`671.7 ms` CPU parallel) · live `serde 1.0.230` (`~1.9B` downloads) & 3 `fastapi` OSV advisories (`2/2` hits) |
| `image_nasa_wikimedia` | `Image` | `3885.9 ms` · refused live URL verification | `symon_public_intel::public_media_search` | `4705.8 ms` (`507.1 ms` CPU) · real NASA Orion Nebula `PIA04227` / `PIA25434` URLs + Public Domain license (`1/1` hit) |
| `cpu_math_offload` | `Code` | `834.5 ms` · **hallucinated `1429`** (wrong) | `symon_public_intel::cpu_code_eval_sandbox` | `4039.3 ms` (`9.8 ms` CPU) · **exact `2615`** (`43*37 + 1024`) verified with timestamp (`1/1` hit) |
| `casual_zero_overhead` | `Chat` | `—` | Skipped dynamically (`0` schemas injected) | `1257.6 ms` (`candidates_count: 0`, `mcp_skipped: true`) |
