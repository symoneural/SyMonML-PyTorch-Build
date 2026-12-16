"""Dedicated loopback HTTP/SSE boundary adapter for NVIDIA Dynamo Rust Frontend.

Parallel to `cpp_hook.py` and `cpp_openweight.py` — strictly opt-in (`SYMON_DYNAMO_BASE_URL`,
default `http://127.0.0.1:18088`), zero impact on live production `symonstack.service` until
explicitly enabled. Uses only Python stdlib (`urllib.request`) so `engine/api/` has zero
dependency on the isolated Dynamo virtualenv.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

DEFAULT_DYNAMO_URL = "http://127.0.0.1:18088"
_ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def dynamo_base_url(override: str | None = None) -> str:
    """Resolve and validate the local NVIDIA Dynamo Frontend URL (loopback-only by default)."""
    raw = (override if override is not None else os.environ.get("SYMON_DYNAMO_BASE_URL", DEFAULT_DYNAMO_URL)).strip()
    url = (raw or DEFAULT_DYNAMO_URL).rstrip("/")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Unsupported Dynamo URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").lower()
    allow_remote = os.environ.get("SYMON_DYNAMO_ALLOW_REMOTE", "0").strip() == "1"
    if not allow_remote and host not in _ALLOWED_LOCAL_HOSTS:
        raise ValueError(
            f"Refusing non-loopback Dynamo host {host!r} (set SYMON_DYNAMO_ALLOW_REMOTE=1 to override)."
        )
    return url


def _open_local(req: urllib.request.Request | str, *, timeout: float):
    """Bypass HTTP proxies for local loopback requests."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(req, timeout=timeout)


def dynamo_health(*, base_url: str | None = None, timeout: float = 1.5) -> dict[str, Any]:
    """Probe the local NVIDIA Dynamo Frontend `/health` and `/v1/models` endpoints."""
    url = dynamo_base_url(base_url)
    try:
        with _open_local(f"{url}/health", timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            try:
                body: Any = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                body = {"raw": raw[:200]}
            return {"up": resp.status == 200, "url": url, "status_code": resp.status, "health": body}
    except Exception as exc:  # noqa: BLE001
        return {"up": False, "url": url, "detail": str(exc)}


def dynamo_models(*, base_url: str | None = None, timeout: float = 2.0) -> dict[str, Any]:
    """List models currently registered in the NVIDIA Dynamo Rust Frontend."""
    url = dynamo_base_url(base_url)
    try:
        with _open_local(f"{url}/v1/models", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return {"object": "list", "data": []}


def dynamo_chat_completion(
    payload: dict[str, Any],
    *,
    base_url: str | None = None,
    timeout: float = 180.0,
) -> dict[str, Any]:
    """Send a non-streaming OpenAI `/v1/chat/completions` request to NVIDIA Dynamo."""
    url = dynamo_base_url(base_url)
    body = {**payload, "stream": False}
    req = urllib.request.Request(
        f"{url}/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with _open_local(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def dynamo_chat_completion_stream(
    payload: dict[str, Any],
    *,
    base_url: str | None = None,
    timeout: float = 180.0,
) -> Iterator[bytes]:
    """Stream raw OpenAI SSE lines from NVIDIA Dynamo `/v1/chat/completions`."""
    url = dynamo_base_url(base_url)
    body = {**payload, "stream": True}
    req = urllib.request.Request(
        f"{url}/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    with _open_local(req, timeout=timeout) as resp:
        for line in resp:
            if line:
                yield line


def dynamo_embeddings(
    payload: dict[str, Any],
    *,
    base_url: str | None = None,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """Send an OpenAI `/v1/embeddings` request to a Dynamo Standalone Encoder worker."""
    url = dynamo_base_url(base_url)
    req = urllib.request.Request(
        f"{url}/v1/embeddings",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with _open_local(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def dynamo_images_generate(
    payload: dict[str, Any],
    *,
    base_url: str | None = None,
    timeout: float = 120.0,
) -> dict[str, Any]:
    """Send an OpenAI `/v1/images/generations` request to a Dynamo Diffusers Decoder worker."""
    url = dynamo_base_url(base_url)
    req = urllib.request.Request(
        f"{url}/v1/images/generations",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with _open_local(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))
