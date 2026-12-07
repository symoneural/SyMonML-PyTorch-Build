# SymonStack — Standalone Native AI Server, Bridges & Portal

Location-independent architecture on Linux (RTX 5070 Ti):
every component communicates strictly over clean transport contracts (`HTTP/REST/SSE`, `MCP stdio / HTTP`, `S3 HTTP`) — zero `shared/` folders, zero cross-folder Python imports, zero Node/npm bloat.

## Three Clean Zones (No Server/Client Confusion)

1. **`engine/` — Headless Server Core** (owns compute and storage)
   - `engine/storage/` (Port **`9000`** / UI **`9001`**): Self-hosted MinIO S3 object storage (`~/minio-data`). Isolated behind HTTP S3 API (zero AGPL linkage into proprietary code).
   - `engine/api/` (Port **`9100`**): Custom FastAPI + Uvicorn REST/SSE server (OpenAI chat completions with token streaming, checkpoint hot-swap from local/MinIO, live teaching + persistent memory, private RTX 5070 Ti telemetry & capacity advisories).
   - `engine/cpp/` (Port **`9200`**): Dedicated native C++ / `llama.cpp` GGUF inference hook (CUDA `sm_120a`).
2. **`SymonTraining/` — Standalone Model Training Repo** (its own Git repo `symoneural/SyMonML-PyTorch-Build`, branch `main` + MinIO `sync_artifacts.sh`)
   - 5 standalone scopes (`learn_by_docs/`, `learn_by_bin/`, `learn_by_code/`, `learn_by_interaction/`, `deploy/`) + `docs/` + `test_all.py`.
3. **`bridges/` — Client↔Server Crossovers** (calls upstream APIs/services as a *client*, serves clean MCP/HTTP locally as a *server*)
   - `bridges/symon-mcp/` (Port **`9300`** + **`stdio`**): Native MCP server exposing `generate`, `chat`, `teach_correction`, `search_memory`, `list_minio_artifacts`, `sync_minio_artifact`, and `gpu_telemetry`.
   - Drop future bridges (`bridges/kalshi/` `:9301`, `bridges/weather/` `:9302`, etc.) right beside it.
4. **`portal/` — Decoupled Web App / Website** (Port **`8000`**)
   - Zero-bloat custom HTML5 + CSS (SyMoNeuRaL obsidian/emerald palette) + vanilla ES modules.
   - Talks **only** over HTTP/SSE to `engine/api` and `bridges/` — can be hosted anywhere without changing a line of server code.

## Quick Commands

```bash
# Check every app's port and live UP/DOWN status
bash ~/SymonStack/ports.sh

# Run full end-to-end verification suite
~/SymonStack/.venv/bin/python ~/SymonStack/verify_stack.py

# Launch API (:9100), MCP HTTP (:9300), and Portal (:8000) together
bash ~/SymonStack/start_stack.sh
```
