# SymonStack Engineering Platform Preflight Report

- **Generated (UTC):** 2026-12-12T22:10:45Z
- **Command:** `.venv/bin/python scripts/engineering_preflight.py` (`make eng-preflight`)
- **Overall Result:** `PASS` (16 passed · 0 warnings · 0 failed)

| Check ID | Status | Verified Output |
| :--- | :--- | :--- |
| `capability_registry` | **PASS** | 115 capabilities across 10 divisions |
| `json_engineering-mcp-config` | **PASS** | platform/mcp/engineering-mcp-config.json valid JSON, secret_leak=False |
| `json_component-registry` | **PASS** | platform/factory/component-registry.json valid JSON, secret_leak=False |
| `json_archetypes` | **PASS** | platform/factory/archetypes.json valid JSON, secret_leak=False |
| `json_pilot-benchmarks` | **PASS** | platform/factory/pilot-benchmarks.json valid JSON, secret_leak=False |
| `json_apple-appstore-checklist` | **PASS** | platform/mobile/apple-appstore-checklist.json valid JSON, secret_leak=False |
| `json_google-play-checklist` | **PASS** | platform/mobile/google-play-checklist.json valid JSON, secret_leak=False |
| `custom_agents` | **PASS** | 23 agents validated; invalid=[] |
| `lifecycle_skills` | **PASS** | 20 skills validated; invalid=[] |
| `mcp_separation` | **PASS** | Internal platform/mcp/ strictly separated from customer engine/api/hooks/open_mcp_gateway.py |
| `symoncloud_disk_guard` | **PASS** | GUARD OK: /home=252G /=104G /tmp=45G /SymonCloud=141G (needed=+0G) |
| `symoncloud_catalog` | **PASS** | 6 cataloged artifacts (updated=2026-12-12T22:00:25Z) |
| `core_toolchains` | **PASS** | All 12 core toolchains present |
| `gpu_hardware` | **PASS** | NVIDIA GeForce RTX 5070 Ti, 20 MiB, 16303 MiB, 36 |
| `live_prod_health` | **PASS** | status=ok inference_ready=True ctx=8192 |
| `signed_ios_ipas` | **PASS** | Staged: ['RavenCalc.ipa', 'SyMoNeuRaL.ipa', 'SymonControl-candidate.ipa'] |
