"""Validated, operator-owned deployment map for trusted SymonStack browser engines.

Only the gateway renderer sees network addresses. App IDs are independent of hosts.
"""
from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass
from pathlib import Path

from shared.app_ids import APP_ID, LOCAL_IDS

_PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


@dataclass(frozen=True)
class BrowserEngine:
    id: str
    name: str
    description: str
    upstream: str
    capabilities: tuple[str, ...] = ("browser-hosted",)

    @property
    def mount(self) -> str:
        return f"/run/{self.id}/"

    def card(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "title": self.name,
            "description": self.description,
            "kind": "hosted",
            "path": self.mount,
            "capabilities": list(self.capabilities),
            "readiness": "ready",
            "access_policy": "per_account_grant",
        }


def _label(value: object, limit: int) -> str:
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit or not value.isprintable():
        raise ValueError("Invalid browser app label")
    return value.strip()


def _capabilities(value: object) -> tuple[str, ...]:
    if value is None:
        return ("browser-hosted",)
    if not isinstance(value, list) or not 1 <= len(value) <= 12:
        raise ValueError("Invalid browser app capabilities")
    cleaned = tuple(_label(item, 32) for item in value)
    return cleaned


def _endpoint(value: object) -> str:
    # Literal sockets only. Never interpolate URL paths, DNS, or user-provided destinations.
    match = re.fullmatch(r"(http|https)://([0-9.]+):([1-9][0-9]{0,4})", str(value))
    if not match:
        raise ValueError("Expected an explicit engine socket")
    scheme, address, port = match.groups()
    ip = ipaddress.IPv4Address(address)
    if not 1 <= int(port) <= 65535:
        raise ValueError("Invalid engine port")
    if address != "127.0.0.1" and (scheme != "https" or not any(ip in net for net in _PRIVATE)):
        raise ValueError("Use loopback or a private HTTPS engine")
    return f"{scheme}://{ip}:{port}"


def read_pool(path: Path) -> dict[str, BrowserEngine]:
    if not path.is_absolute() or path.stat().st_size > 256 * 1024:
        raise ValueError("Expected an absolute, bounded pool file")
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) > 512:
        raise ValueError("Invalid pool")
    apps = {}
    required = {"id", "name", "description", "upstream"}
    allowed = required | {"capabilities"}
    for row in rows:
        if not isinstance(row, dict) or not required.issubset(row) or not set(row).issubset(allowed):
            raise ValueError("Invalid browser app fields")
        key = _label(row["id"], 48)
        if not APP_ID.fullmatch(key) or key in LOCAL_IDS or key in apps:
            raise ValueError("Invalid or repeated browser app ID")
        apps[key] = BrowserEngine(
            key,
            _label(row["name"], 64),
            _label(row["description"], 160),
            _endpoint(row["upstream"]),
            _capabilities(row.get("capabilities")),
        )
    return apps
