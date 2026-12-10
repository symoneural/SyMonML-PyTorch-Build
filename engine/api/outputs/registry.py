"""Catalog loader for Symon's exported HTTP API Outputs (server surface)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

CATALOG_JSON = Path(__file__).resolve().parent / "catalog.json"


class ApiOutputRegistry:
    """Loads the catalog of exported API groups served by engine/api/app.py."""

    def __init__(self, catalog_path: Path | None = None) -> None:
        self.catalog_path = catalog_path or CATALOG_JSON

    def summary(self) -> dict[str, Any]:
        raw = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        return {
            "role": raw.get("role", "api_output_server"),
            "port": int(raw.get("port") or 9100),
            "directory": "engine/api/outputs/ (served by engine/api/app.py)",
            "groups": list(raw.get("outputs") or []),
        }
