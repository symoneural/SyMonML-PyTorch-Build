# SyMoNeuRaL Machine Port & Transport Registry

Every application folder owns a single-line `PORT` file at its root when bound to TCP, while internal host IPC prefers Unix Domain Sockets (`0600`) and `stdio` pipes. Run `bash scripts/ports.sh` (or `make ports`) at any time for live status.

## Port Allocation Convention

| Block | Role | Direction | Examples |
| :--- | :--- | :--- | :--- |
| **`8000–8099`** | **Web Portals (`portal/`)** | Client UI -> UDS/API | `8000` Symon Portal (Waitress + React SPA) |
| **`9000–9099`** | **Object Storage (`engine/storage/`)** | Headless S3 Server | `9000` MinIO S3 API · `9001` MinIO Console |
| **`9100–9199`** | **Engine Webhook Edge (`engine/api/`)** | Caddy Stripe Webhook Edge | `9100` Dedicated Stripe webhook listener (or optional HTTP switch) |
| **`9200–9299`** | **Native C++ Inference (`engine/cpp/`)** | Optional HTTP mode only (`llama-server`, used when `CPP_BASE_URL` is set) | Not bound in production: the live engine `symon-stdio` uses stdin/stdout |
| **`9300–9399`** | **Bridges / MCP (`bridges/`)** | `stdio` primary · optional HTTP | Not bound in production: MCP bridges run over `stdio`; `9300` is a legacy HTTP mode |

## Active Production Topology (Hybrid `uds` + `stdio`)

| Component | Role | Endpoint / Transport | Notes |
| :--- | :--- | :--- | :--- |
| `portal/` | Public Web Portal | `127.0.0.1:8000` (`http`) | Proxies `/api/*` & `/v1/*` over `symon-api.sock` (`0600`) |
| `engine/api/` | FastAPI Engine (uvicorn, 1 worker, started by the portal) | UDS `engine/api/data/symon-api.sock` (`0600`) | Auth, billing, SSE chat, MCP gateway, `/suggest` |
| `engine/api/webhook_edge.py` | Stripe webhook edge | `127.0.0.1:9100` (`http`) | Verifies `Stripe-Signature`, relays to the engine |
| `engine/cpp/` | Symon 27B Native Inference | `stdio` pipe to `build/bin/symon-stdio` (started on the first chat) | `Symon-27B-IQ4_XS.gguf`; settings in [docs/symon-27b.md §4](docs/symon-27b.md#4-what-is-live-and-how-to-check-it) |
| `bridges/mcp-*` | Symon & Public Intel MCP | JSON-RPC over `stdio` | Keyless public MCP + local SSRF-guarded fetchers |
| `engine/storage/` | MinIO S3 Object Store | `127.0.0.1:9000` (`9001` Console) | Checkpoints, exports, and hot DB backups |
| Caddy (`caddy.service`) | Public TLS Gateway | `*:80`, `*:443` | Auto HTTPS + SSE `flush_interval -1`; routes `symoneural.com` |
