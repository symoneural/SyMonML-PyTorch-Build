# Symon 27B Full-Stack AI Server & Fine-Tuning Test Assignment

Derived directly from SyMoNeuRaL's SymonStack production architecture, training pipelines, custom skill domains, and Open MCP tool ecosystem. Use this benchmark assignment to evaluate **Symon 27B** (or any custom Antigravity engineering agent cohort) on building, fine-tuning, hardening, and verifying a complete full-stack AI server from scratch without falling into monolithic scripts, VRAM/RAM exhaustion, or ungrounded tool claims.

---

## Part I — Copy-Paste Test Prompt for Symon (`SymonChat` / `/v1/chat/completions`)

```text
You are Symon 27B (SyMoNeuRaL / SymonSaysLLC). Using everything learned from SymonStack's architecture, engineering skills, and live tools, design and build a complete, self-contained Full-Stack AI Server from scratch inside a clean workspace directory (`./symon_mini_stack/`).

Your solution MUST include:
1. Clean Layer-First Architecture:
   - Separate `engine/` (inference + training + domain tools), `engine/api/` (canonical ASGI entrypoint + schemas + Depends guards + domain routers), `shared/ipc/` (`stdio` + `0600` AF_UNIX UDS transport with `http` switch), `portal/` (thin static/proxy gateway + minimal React UI shell), `bridges/` (MCP JSON-RPC output server + Python SDK client), `training/` (deterministic SFT + DPO fine-tuning recipe, holdout decontamination check, atomic checkpoint recovery, and GGUF export), `tests/`, and `docs/`.
   - Keep zero circular imports and zero framework HTTP coupling inside domain modules.
2. Fine-Tuning Pipeline Grounded in This Stack:
   - Author an offline reproducible PyTorch SFT/LoRA + DPO trainer that verifies zero prompt overlap against held-out eval rows, saves crash-safe `best.pt` + `latest.pt` + `latest.pt.prev` checkpoints (surviving `SIGINT`), supports BF16 assistant-masked live teaching corrections, and exports/validates quantized GGUF inference artifacts with SHA-256 manifests.
3. Production Controls & Hardware Awareness:
   - Implement atomic SQLite WAL (`BEGIN IMMEDIATE`) token reservation/settlement/refund with idempotency keys, SSRF-blocked keyless MCP tool execution wrapping external results inside `<untrusted_external_evidence>` delimiters, bounded GPU VRAM allocation alongside host DDR4 KV/prefix caching (`--cache-ram`), and an offline deterministic symbolic math tool boundary (`eval`/calculator style) instead of mental arithmetic.
4. Skills & Tools Verification:
   - Apply our custom skill methodology (`symoneural-architecture` + Mariya's 9-step `symoneural-progressive-development` cycle + `local-ai-inference` + `model-training-and-eval` + `tool-security-and-auth` + `automated-testing`).
   - Where factual verification helps (e.g. current FastAPI / llama.cpp flags or deterministic math checks), invoke your real tools (`symon_app_ravencalc`, `symon_public_intel`, `context7_mcp`, or repo lookups) and cite real observed outputs; NEVER fabricate tool results, file paths, or benchmark numbers.
5. Deliverables:
   - Complete directory tree, modular source files, unit + integration tests (passing with zero mocked security bypasses), a reproducible quickstart command, and an honest summary of any unverified components or hardware constraints.
```

---

## Part II — Architectural Invariants Graded (From SymonStack Lessons)

| Track | Required Engineering Standard | Common Failure Mode Blocked |
| :--- | :--- | :--- |
| **Composition & Boundaries** | Canonical `engine.api.app` package entrypoint (`uvicorn engine.api.app:app`); HTTP routers in `engine/api/routes/`; domain engines in `engine/app/`, `engine/training/`, `engine/learning/` free of FastAPI `Request` imports. | Blocks `sys.modules["app"]` aliasing, `_API_DIR` sys.path hacks, reverse globals (`set_request_guard`), and monolith bloat. |
| **Transport Hygiene** | Machine-local IPC strictly over `stdin`/`stdout` NDJSON or `0600` `AF_UNIX` UDS via zone-neutral `shared/ipc/`; HTTP only across external/benchmark switch boundaries. | Eliminates accidental unauthenticated loopback TCP ports and `engine -> portal` upward imports. |
| **Billing & Database Safety** | SQLite WAL + foreign keys + `BEGIN IMMEDIATE` hold -> stream/compute -> settle/release; online `.backup()` + `PRAGMA quick_check`. | Prevents race-condition double charges, torn SQLite backups, and free un-metered streams. |
| **Memory, VRAM & Latency** | GPU offload sized with safety headroom (`>= 2 GiB` free VRAM); bounded thinking budget + single-pass tool short-circuiting when no tool is needed; host DDR4 `--cache-ram` utilization (`LimitMEMLOCK=infinity`). | Prevents 16 GB GPU saturation (`92%+`), unnecessary 2x inference passes, and `CommitLimit` overcommit stalls on high-RAM hosts. |
| **Open MCP & First-Party Apps** | Dynamic Top-K tool injection (`<= 6` tools), SSRF private-IP blocking, untrusted evidence isolation, privacy mode (`standard` / `direct_web` / `zero_egress` / `offline`), deterministic compute cards (RavenCalc pattern). | Prevents prompt-injection escalation, full-catalog token bloat, and LLM arithmetic hallucination. |

---

## Part III — Fine-Tuning, Skills & Tool Matrix Checked

1. **Fine-Tuning Pipeline Fidelity (`training/` + `engine/{training,learning}/`):**
   - Data split integrity check matching [`scripts/verify_fresh_holdout_no_overlap.py`](../../scripts/verify_fresh_holdout_no_overlap.py) before training begins.
   - Reproducible seeds (`SEED=42`), deterministic loss/val trajectory logs, crash-safe atomic checkpoint rotation (`latest.pt` / `latest.pt.prev` / `best.pt`), and assistant-only loss masking in interactive live teaching ([`engine/learning/live_teach.py`](../../engine/learning/live_teach.py)).
   - Artifact export verification with SHA-256 digests and storage threshold guard (`symoncloud_storage.sh guard` exit `75` handling).
2. **Custom Skill Domains Applied:**
   - Core Symon 27B domains: `system_admin`, `site_agent`, `coder`, `imager`, `sigils` (`Sigils`/`Symojis`).
   - Workspace lifecycle skills: `symoneural-architecture`, `symoneural-progressive-development` (Mariya's 9-step sequence + contemporaneous commits), `architecture-selection`, `api-creation-and-integration`, `database-and-persistence`, `local-ai-inference`, `model-training-and-eval`, `mcp-server-dev`, `tool-security-and-auth`, `automated-testing`, `frontend-design-and-ui`, `browser-and-mobile-qa`.
3. **Tool & UI Grounding Verification:**
   - Automatically invokes deterministic math (`symon_app_ravencalc`) for equations/calculus/plots and renders `/calculate/`-aligned cards without asking users to switch modes.
   - Generates clean SVG `Sigils` directly in chat without raw HTML crashes, routes creative raster requests cleanly, and supports zero-token `/suggest` feedback capture with confirmation.

---

## Part IV — Automated Verification Commands

Before running this assignment against **live** `Symon 27B`, validate the local routing, governance, and tool substrate:

```bash
# 1. Verify single-root AGENTS.md governance, agent discovery, and Symon unified assistant substrate
PYTHONPATH=. /home/google/SymonStack/.venv/bin/python -m unittest -v \
  tests/test_architecture_governance.py \
  tests/test_unified_assistant.py \
  tests/test_open_mcp_gateway.py \
  tests/test_ravencalc_integration.py \
  tests/test_connector_grounding_and_chat_guard.py \
  tests/test_chat_stop_and_no_guest.py \
  tests/test_stream_progressive.py

# 2. Verify all 23 custom agents and 20 lifecycle skills
PYTHONPATH=. /home/google/SymonStack/.venv/bin/python scripts/engineering_preflight.py
```
