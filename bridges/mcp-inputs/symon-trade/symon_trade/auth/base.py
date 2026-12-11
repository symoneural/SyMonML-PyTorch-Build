"""Auth-provider interface.

Concrete providers:
  * ``KalshiKeySigner``   - API-key signing (Ed25519 / RSA-PSS). No registration.
  * ``KalshiOAuthProvider`` - OAuth bearer token via the built-in login app.
  * ``KalshiBearerProvider`` - a pre-granted bearer token pasted at login.

The client calls ``await provider.headers(method, path)`` before every request.
Signing providers return fresh per-request headers (timestamp + signature depend
on method and path); bearer providers return a static ``Authorization`` header,
refreshing the token first if it is near expiry.
"""
from __future__ import annotations

import abc


class AuthProvider(abc.ABC):
    name: str = "base"

    @property
    @abc.abstractmethod
    def is_authenticated(self) -> bool:
        """True when this provider currently holds usable credentials."""

    @abc.abstractmethod
    async def login(self) -> None:
        """Acquire credentials / token. Idempotent where possible."""

    @abc.abstractmethod
    async def logout(self) -> None:
        """Release and shred all in-memory secrets. Must be idempotent."""

    @abc.abstractmethod
    async def headers(self, method: str, path: str) -> dict[str, str]:
        """Return the auth headers for ``method`` request to signing-path ``path``.

        ``path`` is the full request path INCLUDING the ``/trade-api/v2`` prefix
        and WITHOUT any query string (that is what Kalshi signs).
        """
