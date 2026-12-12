# SyMoNeuRaL Machine Port & Transport Registry

Every application folder owns a single-line `PORT` file at its root when bound to TCP, while internal host IPC prefers Unix Domain Sockets (`0600`) and `stdio` pipes. Run `bash scripts/ports.sh` (or `make ports`) at any time for live status.

## Port Allocation Convention

| Block | Role | Direction | Examples |
| :--- | :--- | :--- | :--- |
| **`8000–8099`** | **Web Portals (`portal/`)** | Client UI -> UDS/API | `8000` Symon Portal (Waitress + React SPA) |
| **`9000–9099`** | **Object Storage (`engine/storage/`)** | Headless S3 Server | `9000` MinIO S3 API · `9001` MinIO Console |
| **`9100–9199`** | **Engine Webhook Edge (`engine/api/`)** | Caddy Stripe Webhook Edge | `9100` Dedicated Stripe webhook listener (or optional HTTP switch) |
| **`9200–9299`** | **Native C++ Inference (`engine/cpp/`)** | Optional HTTP switch | Managed dynamically via `stdio` / `llama-server` |
| **`9300–9399`** | **Bridges / MCP (`bridges/`)** | `stdio` primary · optional HTTP | `9300` Legacy HTTP switch (`stdio` default) |

## Active Production Topology (Hybrid `uds` + `stdio`)

| Component | Role | Endpoint / Transport | Notes |
| :--- | :--- | :--- | :--- |
| `portal/` | Public Web Portal | `127.0.0.1:8000` (`http`) | Proxies `/api/*` & `/v1/*` over `symon-api.sock` (`0600`) |
| `engine/api/` | FastAPI Engine | UDS `~/.config/symon/run/symon-api.sock` | Auth, billing, SSE chat, MCP gateway, `/suggest`, `:9100` webhook edge |
| `engine/cpp/` | Symon 27B Native Inference | `stdio` / internal socket (`symon_stdio.cpp`) | `Symon-27B-IQ4_XS.gguf` (`CPP_GPU_LAYERS=999`) |
| `bridges/mcp-*` | Symon & Public Intel MCP | JSON-RPC over `stdio` | Keyless public MCP + local SSRF-guarded fetchers |
| `engine/storage/` | MinIO S3 Object Store | `127.0.0.1:9000` (`9001` Console) | Checkpoints, exports, and hot DB backups |
| Caddy (`caddy.service`) | Public TLS Gateway | `*:80`, `*:443` | Auto HTTPS + SSE `flush_interval -1`; routes `symoneural.com` |
