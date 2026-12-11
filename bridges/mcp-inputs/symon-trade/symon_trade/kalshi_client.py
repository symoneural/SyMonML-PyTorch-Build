"""Async Kalshi Trade API client (the client side).

Performance-oriented:
  * one shared ``httpx.AsyncClient`` (keep-alive + HTTP/2 when available) reused
    across all calls — no per-request connection setup;
  * signing is computed per request (cheap) and the query string is correctly
    excluded from the signed path;
  * bounded retries with backoff on 429/5xx, honoring ``Retry-After``.

It delegates auth to an :class:`AuthSession` provider and, when a contract is
supplied, runs the handshake's per-response drift check (warn or strict).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from . import handshake as hs
from .auth.session import AuthSession
from .config import Settings

log = logging.getLogger("symon_trade.client")


class KalshiAPIError(Exception):
    def __init__(self, status: int, path: str, body: Any):
        self.status = status
        self.path = path
        self.body = body
        super().__init__(f"Kalshi API {status} on {path}: {body}")


class HandshakeDriftError(Exception):
    """Raised in strict handshake mode when a live response violates the pin."""


class KalshiClient:
    def __init__(
        self,
        session: AuthSession,
        settings: Settings,
        *,
        contract: Optional[dict] = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.contract = contract
        self._prefix = settings.signing_prefix
        headers = {"User-Agent": settings.user_agent, "Accept": "application/json"}
        try:
            self._http = httpx.AsyncClient(
                http2=settings.http2, timeout=settings.request_timeout, headers=headers
            )
        except Exception:  # h2 missing, etc. -> fall back to HTTP/1.1
            self._http = httpx.AsyncClient(
                http2=False, timeout=settings.request_timeout, headers=headers
            )

    async def __aenter__(self) -> "KalshiClient":
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def request(
        self,
        method: str,
        path_template: str,
        *,
        path_params: Optional[dict] = None,
        query: Optional[dict] = None,
        json_body: Optional[dict] = None,
        authed: bool = True,
    ) -> Any:
        """Perform a request. ``path_template`` is prefix-less (e.g. ``/markets/{ticker}``)."""
        concrete = path_template.format(**(path_params or {}))
        url = self.settings.base_url.rstrip("/") + concrete
        signing_path = self._prefix + concrete
        clean_query = {k: v for k, v in (query or {}).items() if v is not None}

        attempt = 0
        while True:
            headers: dict[str, str] = {}
            if authed:
                provider = self.session.provider
                if provider is None or not provider.is_authenticated:
                    raise KalshiAPIError(401, concrete, "not authenticated; call login first")
                headers = await provider.headers(method, signing_path)
            try:
                resp = await self._http.request(
                    method.upper(), url, params=clean_query or None, json=json_body, headers=headers
                )
            except httpx.TimeoutException as exc:
                if attempt < self.settings.max_retries:
                    await self._backoff(attempt)
                    attempt += 1
                    continue
                raise KalshiAPIError(0, concrete, f"timeout: {exc}") from exc

            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.settings.max_retries:
                await self._backoff(attempt, resp.headers.get("Retry-After"))
                attempt += 1
                continue

            if resp.status_code >= 400:
                raise KalshiAPIError(resp.status_code, concrete, _safe_body(resp))

            data = _safe_body(resp)
            self._check_handshake(method, path_template, data)
            return data

    def _check_handshake(self, method: str, path_template: str, data: Any) -> None:
        if not self.contract or self.settings.handshake_mode == "off":
            return
        problems = hs.response_problems(self.contract, method, path_template, data)
        if not problems:
            return
        msg = f"handshake drift on {method} {path_template}: {'; '.join(problems)}"
        if self.settings.handshake_mode == "strict":
            raise HandshakeDriftError(msg)
        log.warning(msg)

    async def _backoff(self, attempt: int, retry_after: Optional[str] = None) -> None:
        if retry_after:
            try:
                await asyncio.sleep(min(float(retry_after), 30.0))
                return
            except ValueError:
                pass
        await asyncio.sleep(min(0.5 * (2 ** attempt), 8.0))

    # convenience wrappers
    async def get(self, path_template, **kw):
        return await self.request("GET", path_template, **kw)

    async def post(self, path_template, **kw):
        return await self.request("POST", path_template, **kw)

    async def delete(self, path_template, **kw):
        return await self.request("DELETE", path_template, **kw)

    async def put(self, path_template, **kw):
        return await self.request("PUT", path_template, **kw)


def _safe_body(resp: httpx.Response) -> Any:
    ctype = resp.headers.get("Content-Type", "")
    if "application/json" in ctype:
        try:
            return resp.json()
        except Exception:
            pass
    return resp.text
