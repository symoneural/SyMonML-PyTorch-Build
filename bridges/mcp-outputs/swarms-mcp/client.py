"""Thin HTTP API client used by the Antigravity Swarms MCP server.

Calls SymonStack's authenticated `/api/swarms/runs` endpoints directly over HTTP
without duplicating Swarms SDK execution or Neon Postgres persistence logic.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

_STACK_ROOT = str(Path(__file__).resolve().parents[3])
if _STACK_ROOT not in sys.path:
    sys.path.insert(0, _STACK_ROOT)

from shared.auth.symonoauth import get_runtime_secret

DEFAULT_API_URL = "http://127.0.0.1:9100"
DEFAULT_TIMEOUT_SEC = 120.0


class SwarmsApiClientError(RuntimeError):
    """Sanitized error returned when calling the SymonStack Swarms API fails."""


def resolve_api_url(explicit_url: str | None = None) -> str:
    raw = (explicit_url if explicit_url is not None else os.environ.get("SYMON_API_URL", "")).strip()
    url = (raw or DEFAULT_API_URL).rstrip("/")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise SwarmsApiClientError("SYMON_API_URL must be a valid http:// or https:// URL.")
    return url


def resolve_api_token(explicit_token: str | None = None) -> str:
    if explicit_token is not None:
        tok = explicit_token.strip()
    else:
        tok = (
            get_runtime_secret("SYMON_API_TOKEN")
            or get_runtime_secret("SYMON_ADMIN_TOKEN")
        )
    if not tok:
        raise SwarmsApiClientError(
            "Authentication token missing. Authenticate via SymonOAuth or set SYMON_API_TOKEN in process env."
        )
    return tok


def resolve_auth_headers(explicit_token: str | None = None) -> dict[str, str]:
    """Resolve auth headers strictly from RAM (SymonOAuth broker/FD) or process env."""
    if explicit_token is not None:
        tok = explicit_token.strip()
        if not tok:
            raise SwarmsApiClientError("Authentication token is empty.")
        return {"Authorization": f"Bearer {tok}"}

    bearer = get_runtime_secret("SYMON_API_TOKEN") or get_runtime_secret("SYMON_ADMIN_TOKEN")
    if bearer:
        return {"Authorization": f"Bearer {bearer}"}

    session_cookie = get_runtime_secret("SYMON_SESSION_COOKIE")
    if session_cookie:
        return {"Cookie": f"symon_session={session_cookie}"}

    raise SwarmsApiClientError(
        "No active SymonOAuth session. Authenticate via SymonOAuth (Alt+Space or `scripts/symonoauth.py session`)."
    )


def resolve_timeout_sec(explicit_timeout: float | None = None) -> float:
    if explicit_timeout is not None:
        val = float(explicit_timeout)
    else:
        raw = os.environ.get("SWARMS_MCP_TIMEOUT_SEC", str(DEFAULT_TIMEOUT_SEC)).strip()
        try:
            val = float(raw)
        except ValueError:
            val = DEFAULT_TIMEOUT_SEC
    return max(5.0, min(val, 600.0))


def _extract_error_detail(status_code: int, body_text: str) -> str:
    try:
        parsed = json.loads(body_text)
        if isinstance(parsed, dict) and parsed.get("detail"):
            detail = parsed["detail"]
            if isinstance(detail, str):
                return f"SymonStack API error ({status_code}): {detail}"
            return f"SymonStack API error ({status_code}): {json.dumps(detail)}"
    except json.JSONDecodeError:
        pass
    snippet = body_text.strip()[:240]
    return f"SymonStack API error ({status_code}){f': {snippet}' if snippet else ''}"


class SwarmsApiClient:
    """HTTP client forwarding MCP tool calls to SymonStack's `/api/swarms` routes."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_token: str | None = None,
        timeout_sec: float | None = None,
    ) -> None:
        self._explicit_base_url = base_url
        self._explicit_api_token = api_token
        self._explicit_timeout_sec = timeout_sec

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        base = resolve_api_url(self._explicit_base_url)
        auth_headers = resolve_auth_headers(self._explicit_api_token)
        timeout = resolve_timeout_sec(self._explicit_timeout_sec)

        url = f"{base}{path}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {
            "Accept": "application/json",
            **auth_headers,
        }
        if body is not None:
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise SwarmsApiClientError(_extract_error_detail(exc.code, err_body)) from exc
        except urllib.error.URLError as exc:
            raise SwarmsApiClientError(
                f"Unable to reach SymonStack API at {base}: {exc.reason}"
            ) from exc
        except TimeoutError as exc:
            raise SwarmsApiClientError(f"SymonStack API request timed out after {timeout:.0f}s.") from exc

        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SwarmsApiClientError("SymonStack API returned a non-JSON response.") from exc
        if not isinstance(decoded, dict):
            raise SwarmsApiClientError("SymonStack API returned an unexpected payload type.")
        return decoded

    def start_run(
        self,
        *,
        task: str,
        agent_name: str = "symon-swarms-agent",
        system_prompt: str = "",
        agent_description: str = "",
        wait: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "task": task,
            "agent_name": agent_name,
            "wait": bool(wait),
        }
        if system_prompt:
            payload["system_prompt"] = system_prompt
        if agent_description:
            payload["agent_description"] = agent_description
        return self._request_json("POST", "/api/swarms/runs", payload)

    def get_run(self, run_id: str) -> dict[str, Any]:
        clean_id = run_id.strip()
        if not clean_id:
            raise SwarmsApiClientError("run_id is required.")
        quoted = urllib.parse.quote(clean_id, safe="")
        return self._request_json("GET", f"/api/swarms/runs/{quoted}")
