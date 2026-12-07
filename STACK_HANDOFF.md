# SymonStack — Full Machine Handoff (`~/SymonStack`)

> Read this first when starting a new conversation bound to `/home/google/SymonStack`.

## 1. Verified Current State (All Green)
- **Workspace & Git Repo Root:** `/home/google/SymonStack` (`git@github.com:symoneural/SyMonML-PyTorch-Build.git`, branch `main`; unified `.git` + `.venv` at root).
- **MinIO S3 Storage (`systemd --user minio.service`):** `[UP]` at `http://127.0.0.1:9000` (Web Console `http://127.0.0.1:9001`, credentials in `~/.config/minio/env`, data in `/home/google/minio-data`, bucket `local/symon-model-training`).
  - **13/13 artifacts (16.73 GiB) byte-verified `[OK]`** via `bash ~/SymonStack/SymonTraining/sync_artifacts.sh verify`.
- **`SymonTraining/test_all.py`:** **10/10 PASSED** (`17.4s`).
- **`SymonStack/verify_stack.py`:** **ALL STACK CHECKS PASSED** (`8.1s` — layout, zero cross-zone imports, bash syntax, MinIO S3, live FastAPI GPU SSE streaming, Teach/Memory, MCP `stdio`, MCP `HTTP/SSE`, and decoupled Portal).

## 2. Architecture & Non-Negotiables
- **100% native, zero bloat, zero `shared/` folders, zero cross-zone Python imports, zero Node/npm bloat.**
- **Location-independent separation** across 4 clean top-level folders:
  - `SymonTraining/` — Independent Git repo with 5 standalone training/export scopes (`learn_by_docs/`, `learn_by_bin/`, `learn_by_code/`, `learn_by_interaction/`, `deploy/`) + `docs/` + `sync_artifacts.sh` + `test_all.py`.
  - `engine/` — Headless server core:
    - `engine/storage/` (Port `9000` / UI `9001`): MinIO S3 manifest (isolated behind HTTP S3 API — zero AGPL linkage).
    - `engine/api/` (Port `9100`): FastAPI + Uvicorn REST/SSE server with dedicated `hooks/` (`model_hook`, `teach_hook`, `minio_hook`, `telemetry_hook`, `cpp_hook`).
    - `engine/cpp/` (Port `9200`): Dedicated native C++ `llama-server` slot (CUDA `sm_120a` for RTX 5070 Ti).
  - `bridges/` — Client↔Server crossovers (upstream client → local MCP/HTTP server):
    - `bridges/symon-mcp/` (Port `9300` HTTP/SSE + silent `stdio`): 7 MCP tools (`generate`, `chat`, `teach_correction`, `search_memory`, `list_minio_artifacts`, `sync_minio_artifact`, `gpu_telemetry`).
    - Reserved bridge slots: `bridges/kalshi/` (`:9301`), `bridges/weather/` (`:9302`), etc.
  - `portal/` (Port `8000`) — 100% decoupled Web App in pure HTML5/CSS/vanilla ES modules using the SyMoNeuRaL obsidian/emerald palette (`#0e100f` / `#161a18` / `#2ee08a` / `#ffab3d`).
- **Port Registry:** Every app owns a root `PORT` file. Run `bash ~/SymonStack/ports.sh` anytime to view live `[UP]`/`[DOWN]` status (`80xx` Portals / `8080` IPTV, `90xx` Storage, `91xx` FastAPI apps, `92xx` C++ inference, `93xx` MCP Bridges).
- **User Rules:** Never make unilateral decisions about what gets committed, ignored, or pushed; never launch multi-hour training without asking; follow `SymonTraining/docs/HANDOFF.md` for training details.

## 3. Daily Commands
```bash
bash ~/SymonStack/ports.sh                                        # Live port & status map
bash ~/SymonStack/start_stack.sh                                  # Launch Portal (:8000), API (:9100), MCP (:9300)
~/SymonStack/.venv/bin/python ~/SymonStack/verify_stack.py
~/SymonStack/.venv/bin/python ~/SymonStack/SymonTraining/test_all.py
bash ~/SymonStack/SymonTraining/sync_artifacts.sh verify          # push | pull | verify | list
```
