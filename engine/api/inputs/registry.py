"""Registry & adapters for Symon's external API Inputs (client integrations)."""

from __future__ import annotations

import json
import time
import urllib.parse
from pathlib import Path
from typing import Any

from engine.api.inputs.base import BaseApiInput

CLIENTS_JSON = Path(__file__).resolve().parent / "clients.json"


class AnthropicApiInput(BaseApiInput):
    """Client adapter for Anthropic Messages API (https://api.anthropic.com/v1)."""

    ANTHROPIC_VERSION = "2023-06-01"

    def list_models(self) -> dict[str, Any]:
        return self.request_json(
            "GET",
            "/models?limit=10",
            extra_headers={"anthropic-version": self.ANTHROPIC_VERSION},
            timeout=10.0,
        )

    def create_message(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str = "claude-3-7-sonnet-latest",
        max_tokens: int = 512,
    ) -> dict[str, Any]:
        return self.request_json(
            "POST",
            "/messages",
            {"model": model, "max_tokens": max_tokens, "messages": messages},
            extra_headers={"anthropic-version": self.ANTHROPIC_VERSION},
        )

    def probe(self) -> dict[str, Any]:
        data = self.list_models()
        ids = [m.get("id") for m in (data.get("data") or [])[:5]]
        return {"models_preview": ids}


class OpenAiApiInput(BaseApiInput):
    """Client adapter for OpenAI Platform API (https://api.openai.com/v1)."""

    def list_models(self) -> dict[str, Any]:
        return self.request_json("GET", "/models", timeout=10.0)

    def chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str = "gpt-4.1-mini",
        max_tokens: int = 512,
    ) -> dict[str, Any]:
        return self.request_json(
            "POST",
            "/chat/completions",
            {"model": model, "max_tokens": max_tokens, "messages": messages},
        )

    def probe(self) -> dict[str, Any]:
        data = self.list_models()
        ids = [m.get("id") for m in (data.get("data") or [])[:5]]
        return {"models_preview": ids}


class KalshiApiInput(BaseApiInput):
    """Read-only public market adapter for Kalshi API v2 (never trades/orders)."""

    def get_exchange_status(self) -> dict[str, Any]:
        return self.request_json("GET", "/exchange/status", timeout=8.0)

    def list_markets(self, *, limit: int = 10, status: str = "open") -> dict[str, Any]:
        qs = urllib.parse.urlencode({"limit": max(1, min(int(limit), 100)), "status": status})
        return self.request_json("GET", f"/markets?{qs}", timeout=8.0)

    def probe(self) -> dict[str, Any]:
        return {"exchange": self.get_exchange_status()}


class WeatherApiInput(BaseApiInput):
    """Read-only public forecast adapter backed by Open-Meteo."""

    def get_forecast(self, *, latitude: float, longitude: float) -> dict[str, Any]:
        qs = urllib.parse.urlencode(
            {
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,wind_speed_10m,weather_code",
            }
        )
        return self.request_json("GET", f"/forecast?{qs}", timeout=8.0)

    def probe(self) -> dict[str, Any]:
        return self.get_forecast(latitude=40.7128, longitude=-74.0060)


class HuggingFaceApiInput(BaseApiInput):
    """Read-only dataset/model repository metadata adapter for commercial corpus & commissioning checks."""

    def get_dataset_info(self, repo_id: str) -> dict[str, Any]:
        clean = repo_id.strip("/")
        return self.request_json("GET", f"/datasets/{clean}", timeout=8.0)

    def get_model_info(self, repo_id: str) -> dict[str, Any]:
        clean = repo_id.strip("/")
        return self.request_json("GET", f"/models/{clean}", timeout=8.0)

    def probe(self) -> dict[str, Any]:
        info = self.get_dataset_info("HuggingFaceFW/fineweb-edu")
        return {"id": info.get("id"), "downloads": info.get("downloads")}


_CLASS_MAP: dict[str, type[BaseApiInput]] = {
    "anthropic_api": AnthropicApiInput,
    "openai_api": OpenAiApiInput,
    "kalshi_api": KalshiApiInput,
    "weather_api": WeatherApiInput,
    "huggingface_api": HuggingFaceApiInput,
}


class ApiInputRegistry:
    """Thread-safe directory and client factory for external API Inputs."""

    def __init__(self, catalog_path: Path | None = None) -> None:
        self.catalog_path = catalog_path or CLIENTS_JSON
        self._clients: dict[str, BaseApiInput] = {}
        self.reload()

    def reload(self) -> None:
        raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        clients: dict[str, BaseApiInput] = {}
        for spec in raw.get("inputs") or []:
            cid = str(spec["id"])
            cls = _CLASS_MAP.get(cid, BaseApiInput)
            clients[cid] = cls(spec)
        self._clients = clients

    def list_inputs(self) -> list[dict[str, Any]]:
        return [c.status_dict() for c in self._clients.values()]

    def get(self, client_id: str) -> BaseApiInput:
        if client_id not in self._clients:
            raise KeyError(f"Unknown API input client: {client_id}")
        return self._clients[client_id]

    def probe(self, client_id: str) -> dict[str, Any]:
        client = self.get(client_id)
        t0 = time.perf_counter()
        if client.requires_key and not client.key_present():
            return {
                "ok": False,
                "client_id": client.id,
                "state": client.state(),
                "latency_ms": 0.0,
                "error": f"Missing {client.env_var} environment secret.",
            }
        try:
            probe_fn = getattr(client, "probe", None)
            preview = probe_fn() if callable(probe_fn) else {}
            return {
                "ok": True,
                "client_id": client.id,
                "state": client.state(),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "preview": preview,
            }
        except Exception as exc:
            return {
                "ok": False,
                "client_id": client.id,
                "state": client.state(),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "error": str(exc),
            }
