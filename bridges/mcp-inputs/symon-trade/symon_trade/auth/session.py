"""Authentication session lifecycle.

Owns the *current* auth provider and the login/logout transitions. A logout (or
switching providers) always shreds the outgoing provider's secrets first, which
is how "authenticate on credential entry, shred on logout" is enforced centrally.
"""
from __future__ import annotations

import logging
from typing import Optional

from ..config import Settings
from .base import AuthProvider
from .keysigner import KalshiKeySigner
from .oauth import KalshiBearerProvider, KalshiOAuthProvider

log = logging.getLogger("symon_trade.auth")


class AuthSession:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._provider: Optional[AuthProvider] = None

    @property
    def provider(self) -> Optional[AuthProvider]:
        return self._provider

    @property
    def is_authenticated(self) -> bool:
        return self._provider is not None and self._provider.is_authenticated

    @property
    def mode(self) -> Optional[str]:
        return self._provider.name if self._provider else None

    async def autologin(self) -> bool:
        """Log in non-interactively from env config, if possible.

        api_key / bearer can start automatically; oauth needs an interactive
        login() call (browser), so it is skipped here.
        """
        s = self.settings
        try:
            if s.auth_mode == "api_key" and s.key_id and (s.private_key_pem or s.private_key_path):
                await self.login("api_key")
                return True
            if s.auth_mode == "bearer" and s.bearer_token:
                await self.login("bearer")
                return True
        except Exception as exc:  # pragma: no cover - env dependent
            log.warning("autologin failed: %s", exc)
        return False

    async def login(self, method: Optional[str] = None, **creds) -> AuthProvider:
        """Switch to a freshly-authenticated provider, shredding the previous one.

        method: "api_key" | "oauth" | "bearer" (defaults to settings.auth_mode).
        creds (optional, override env):
            api_key: key_id, private_key_pem OR private_key_path
            bearer:  token
        """
        s = self.settings
        method = (method or s.auth_mode or "api_key").lower()
        await self.logout()  # shred any prior secrets before acquiring new ones

        if method == "api_key":
            key_id = creds.get("key_id") or s.key_id
            pem = creds.get("private_key_pem") or s.private_key_pem
            path = creds.get("private_key_path") or s.private_key_path
            if not key_id or not (pem or path):
                raise ValueError("api_key login needs key_id and a private key (pem or path)")
            provider: AuthProvider = (
                KalshiKeySigner.from_file(key_id, path) if (path and not pem)
                else KalshiKeySigner(key_id, pem)
            )
        elif method == "bearer":
            token = creds.get("token") or s.bearer_token
            if not token:
                raise ValueError("bearer login needs a token")
            provider = KalshiBearerProvider(token)
        elif method == "oauth":
            provider = KalshiOAuthProvider(
                authorize_url=s.oauth_authorize_url,
                token_url=s.oauth_token_url,
                client_id=s.oauth_client_id,
                scopes=s.oauth_scopes,
                client_secret=s.oauth_client_secret,
                redirect_port=s.oauth_redirect_port,
            )
        else:
            raise ValueError(f"unknown auth method {method!r}")

        await provider.login()
        self._provider = provider
        log.info("authenticated via %s", provider.name)
        return provider

    async def logout(self) -> None:
        if self._provider is not None:
            try:
                await self._provider.logout()
            finally:
                self._provider = None

    def status(self) -> dict:
        return {
            "authenticated": self.is_authenticated,
            "mode": self.mode,
            "environment": self.settings.environment,
            "release_mode": self.settings.release_mode,
            "writes_enabled": self.settings.enable_writes and self.settings.release_mode == "trading",
        }
