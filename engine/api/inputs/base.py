"""Stdlib HTTP base client and strict key-redacted descriptor for API Inputs."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


class BaseApiInput:
    """Base adapter for an external upstream REST API consumed by Symon as a client."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = dict(spec)
        self.id = str(spec["id"])
        self.name = str(spec["name"])
        self.base_url = str(spec["base_url"]).rstrip("/")
        self.env_var = str(spec.get("env_var") or "")
        self.requires_key = bool(spec.get("requires_key", True))
        self.read_only = bool(spec.get("read_only", True))
        self.auth_type = str(spec.get("auth_type") or "none")

    def api_key(self) -> str:
        return os.environ.get(self.env_var, "").strip() if self.env_var else ""

    def key_present(self) -> bool:
        return bool(self.api_key())

    def state(self) -> str:
        if not self.requires_key:
            return "ready_public" if not self.env_var or not self.key_present() else "configured"
        return "configured" if self.key_present() else "not_configured"

    def status_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "direction": "input",
            "base_url": self.base_url,
            "auth_type": self.auth_type,
            "env_var": self.env_var or None,
            "requires_key": self.requires_key,
            "key_present": self.key_present(),
            "state": self.state(),
            "read_only": self.read_only,
            "capabilities": list(self.spec.get("capabilities") or []),
            "description": str(self.spec.get("description") or ""),
        }

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        key = self.api_key()
        if key:
            if self.auth_type == "x-api-key":
                headers["x-api-key"] = key
            elif self.auth_type in ("bearer", "optional_bearer"):
                headers["Authorization"] = f"Bearer {key}"
        return headers

    def request_json(
        self,
        method: str,
        rel_path: str,
        payload: dict[str, Any] | None = None,
        *,
        extra_headers: dict[str, str] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        if self.requires_key and not self.key_present():
            raise RuntimeError(
                f"{self.name} ({self.id}) is not configured: set {self.env_var} in environment first."
            )
        headers = self._headers()
        if extra_headers:
            headers.update(extra_headers)
        url = f"{self.base_url}/{rel_path.lstrip('/')}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}
