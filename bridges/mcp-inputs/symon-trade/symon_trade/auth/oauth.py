"""OAuth bearer-token providers (the built-in login app's credential side).

``KalshiOAuthProvider``  - runs the loopback auth-code+PKCE flow, holds the
                           access/refresh tokens in shreddable buffers, refreshes
                           when near expiry, and shreds everything on logout.
``KalshiBearerProvider`` - wraps a token the user already holds (pasted at login
                           or set via env), same ephemeral/shred lifecycle.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from ..oauth_app import TokenSet, refresh_access_token, run_login_flow
from ..secrets import SecureBuffer
from .base import AuthProvider

_REFRESH_SKEW_S = 60.0  # refresh this many seconds before expiry


class KalshiOAuthProvider(AuthProvider):
    name = "oauth"

    def __init__(
        self,
        *,
        authorize_url: Optional[str],
        token_url: Optional[str],
        client_id: Optional[str],
        scopes: str = "",
        client_secret: Optional[str] = None,
        redirect_port: int = 8731,
    ) -> None:
        self._authorize_url = authorize_url
        self._token_url = token_url
        self._client_id = client_id
        self._scopes = scopes
        self._secret = SecureBuffer(client_secret) if client_secret else None
        self._redirect_port = redirect_port

        self._access: Optional[SecureBuffer] = None
        self._refresh: Optional[SecureBuffer] = None
        self._expires_at: Optional[float] = None
        self._scope_granted: Optional[str] = None
        self._lock = asyncio.Lock()

    @property
    def is_authenticated(self) -> bool:
        if self._access is None or self._access.shredded:
            return False
        if self._expires_at is None:
            return True
        if time.time() < self._expires_at - _REFRESH_SKEW_S:
            return True
        # expired but refreshable still counts as authenticated
        return self._refresh is not None and not self._refresh.shredded

    def _store(self, tokens: TokenSet) -> None:
        old_access, old_refresh = self._access, self._refresh
        self._access = SecureBuffer(tokens.access_token)
        self._refresh = SecureBuffer(tokens.refresh_token) if tokens.refresh_token else None
        self._expires_at = tokens.expires_at
        self._scope_granted = tokens.scope
        if old_access:
            old_access.shred()
        if old_refresh:
            old_refresh.shred()

    async def login(self) -> None:
        # The interactive flow is blocking (browser + loopback server); run it off
        # the event loop so we don't stall other tasks.
        secret = self._secret.text() if self._secret else None
        tokens = await asyncio.to_thread(
            run_login_flow,
            authorize_url=self._authorize_url,
            token_url=self._token_url,
            client_id=self._client_id,
            scopes=self._scopes,
            redirect_port=self._redirect_port,
            client_secret=secret,
        )
        self._store(tokens)

    async def _ensure_fresh(self) -> None:
        if self._access is None:
            raise RuntimeError("not logged in (oauth)")
        if self._expires_at is None or time.time() < self._expires_at - _REFRESH_SKEW_S:
            return
        if self._refresh is None or self._refresh.shredded:
            raise RuntimeError("oauth access token expired and no refresh token available; log in again")
        async with self._lock:
            if self._expires_at and time.time() < self._expires_at - _REFRESH_SKEW_S:
                return
            secret = self._secret.text() if self._secret else None
            tokens = await asyncio.to_thread(
                refresh_access_token,
                token_url=self._token_url,
                client_id=self._client_id,
                refresh_token=self._refresh.text(),
                client_secret=secret,
                scopes=self._scopes,
            )
            self._store(tokens)

    async def headers(self, method: str, path: str) -> dict[str, str]:
        await self._ensure_fresh()
        return {"Authorization": f"Bearer {self._access.text()}"}

    async def logout(self) -> None:
        for buf in (self._access, self._refresh):
            if buf:
                buf.shred()
        self._access = None
        self._refresh = None
        self._expires_at = None
        self._scope_granted = None


class KalshiBearerProvider(AuthProvider):
    """A pre-granted bearer token, held ephemerally."""

    name = "bearer"

    def __init__(self, token: str) -> None:
        if not token:
            raise ValueError("bearer token is required")
        self._token: Optional[SecureBuffer] = SecureBuffer(token)

    @property
    def is_authenticated(self) -> bool:
        return self._token is not None and not self._token.shredded

    async def login(self) -> None:
        if self._token is None:
            raise RuntimeError("bearer provider has been logged out; construct a new one")

    async def headers(self, method: str, path: str) -> dict[str, str]:
        if self._token is None:
            raise RuntimeError("not logged in (bearer)")
        return {"Authorization": f"Bearer {self._token.text()}"}

    async def logout(self) -> None:
        if self._token:
            self._token.shred()
        self._token = None
