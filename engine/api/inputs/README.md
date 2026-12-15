# engine/api/inputs/ — Symon as HTTP API Client (Upstream External APIs)

This directory owns **API Inputs**: external HTTP/REST APIs that **Symon calls as a client**.
It mirrors `bridges/mcp-inputs/` cleanly:

- `anthropic_api` — Anthropic Messages API (`ANTHROPIC_API_KEY`)
- `openai_api` — OpenAI Responses / Chat API (`OPENAI_API_KEY`)
- `kalshi_api` — Kalshi Trade API v2 public read-only market status (`KALSHI_API_KEY` optional; zero order/trade execution)
- `weather_api` — Open-Meteo Forecast API (public read-only weather telemetry, no API key required)
- `xweather_api` — Xweather Data API (`XWEATHER_CLIENT_ID` / `XWEATHER_CLIENT_SECRET`, read-only weather telemetry powering `bridges/mcp-inputs/symon-weather`)
- `huggingface_api` — HuggingFace Hub API (`HF_TOKEN` optional; read-only model/dataset metadata for commissioning)

Secrets are read **strictly from environment variables at call time**, never committed to Git, and never echoed in API responses or logs.
