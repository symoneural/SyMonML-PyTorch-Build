# engine/api/outputs/ — Symon as HTTP/REST API Server

This directory documents and catalogs **API Outputs**: the HTTP/REST & SSE endpoints that **Symon exports** to browsers, operators, and OpenAI-compatible clients via `engine/api/app.py` (port `9100`).

It mirrors `bridges/mcp-outputs/symon-mcp/` so inbound external dependencies (`engine/api/inputs/`) and outbound served surfaces (`engine/api/outputs/` + `app.py`) remain clearly separated.
