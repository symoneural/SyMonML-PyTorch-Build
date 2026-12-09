# SyMoNeuRaL Machine Port Registry (`~/SymonStack`)

Every application folder owns a single-line `PORT` file at its root.
Run `bash ~/SymonStack/scripts/ports.sh` (or `make ports`) at any time to see every app, its role, its port, and whether it is `[UP]` or `[DOWN]`.

## Memory-Friendly Port Blocks

| Block | Role | Direction | Examples |
| :--- | :--- | :--- | :--- |
| **`8000–8099`** | **Web Portals / UIs** (`portal/`) | Client UI → talks to API/Bridges | `8000` Symon Portal · `8080` Reserved IPTV/Restream |
| **`9000–9099`** | **Object Storage** (`engine/storage/`) | Headless S3 Server | `9000` MinIO S3 API · `9001` MinIO Console |
| **`9100–9199`** | **FastAPI / App REST APIs** (`engine/api/`, future apps) | Headless Server | `9100` Symon Core API · `9101–9199` Next 20+ apps |
| **`9200–9299`** | **Native C++ / GPU Inference** (`engine/cpp/`) | Headless Server | `9200` `llama-server` (CUDA GGUF) |
| **`9300–9399`** | **Bridges / MCP Servers** (`bridges/`) | Client to upstream ↔ Server to local/HTTP | `9300` Symon MCP · `9301` Kalshi · `9302` Weather |

## Active Assignments

| App Path | Role | Port | Endpoint | Transport |
| :--- | :--- | :---: | :--- | :--- |
| `portal/` | CLIENT (Web App) | `8000` | `http://127.0.0.1:8000` | HTTP Static → REST/SSE |
| *(reserved)* | MEDIA / IPTV | `8080` | `http://127.0.0.1:8080` | HTTP |
| `engine/storage/` | SERVER (MinIO S3) | `9000` | `http://127.0.0.1:9000` | S3 HTTP (`9001` WebUI) |
| `engine/api/` | SERVER (FastAPI) | `9100` | `http://127.0.0.1:9100` | REST + SSE |
| `engine/cpp/` | SERVER (C++ GGUF) | `9200` | `http://127.0.0.1:9200` | OpenAI HTTP |
| `bridges/symon-mcp/` | BRIDGE (MCP) | `9300` | `http://127.0.0.1:9300/mcp` | `stdio` + HTTP/SSE |
| `bridges/kalshi/` *(slot)* | BRIDGE (MCP) | `9301` | `http://127.0.0.1:9301/mcp` | `stdio` + HTTP/SSE |
| `bridges/weather/` *(slot)* | BRIDGE (MCP) | `9302` | `http://127.0.0.1:9302/mcp` | `stdio` + HTTP/SSE |
