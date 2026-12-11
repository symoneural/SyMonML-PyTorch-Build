"""Kalshi API-key request signing (Ed25519 or RSA-PSS).

Implements the ``KALSHI-ACCESS-*`` scheme exactly as documented at
https://docs.kalshi.com/getting_started/api_keys :

    signed_text = f"{timestamp_ms}{HTTP_METHOD}{path}"
        timestamp_ms : current time in MILLISECONDS, as a string
        HTTP_METHOD  : upper-case verb ("GET", "POST", "DELETE", ...)
        path         : request path INCLUDING "/trade-api/v2", WITHOUT query string

    headers:
        KALSHI-ACCESS-KEY       = <key id>
        KALSHI-ACCESS-TIMESTAMP = <timestamp_ms>
        KALSHI-ACCESS-SIGNATURE = base64(sign(signed_text))

    Ed25519 : sign the UTF-8 text directly (RFC 8032).
    RSA      : RSA-PSS, SHA-256, MGF1(SHA-256), salt length == digest length (32).

The timestamp must be within ~30s of Kalshi's clock or the request is rejected
with HTTP 401 ``header_timestamp_expired``. The key type is determined from the
PARSED key, never from the PEM header (Kalshi notes the header is not reliable).
"""
from __future__ import annotations

import base64
import time
from typing import Optional
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

from ..secrets import SecureBuffer
from .base import AuthProvider

API_PREFIX = "/trade-api/v2"


class KalshiKeySigner(AuthProvider):
    """Signs requests with a Kalshi API private key (Ed25519 or RSA)."""

    name = "api_key"

    def __init__(
        self,
        key_id: str,
        private_key_pem: "str | bytes",
        *,
        password: Optional[bytes] = None,
    ) -> None:
        if not key_id:
            raise ValueError("key_id is required for API-key auth")
        self._key_id = key_id
        # Load the key, then shred the PEM source immediately.
        pem_buf = SecureBuffer(private_key_pem)
        try:
            self._key = serialization.load_pem_private_key(pem_buf.bytes(), password=password)
        finally:
            pem_buf.shred()
        if isinstance(self._key, ed25519.Ed25519PrivateKey):
            self._kind = "ed25519"
        elif isinstance(self._key, rsa.RSAPrivateKey):
            self._kind = "rsa"
        else:
            raise ValueError(
                f"unsupported key type {type(self._key).__name__!r}; expected Ed25519 or RSA"
            )
        self._active = True

    @classmethod
    def from_file(cls, key_id: str, path: str, *, password: Optional[bytes] = None) -> "KalshiKeySigner":
        with open(path, "rb") as fh:
            pem = fh.read()
        return cls(key_id, pem, password=password)

    @property
    def key_kind(self) -> str:
        return self._kind

    @property
    def is_authenticated(self) -> bool:
        return self._active and self._key is not None

    async def login(self) -> None:
        if self._key is None:
            raise RuntimeError("signer has been logged out; construct a new one")

    async def logout(self) -> None:
        # CPython cannot zero the key object's internal buffers, but dropping
        # every reference makes it collectible immediately and unusable here.
        self._key = None
        self._active = False

    # --- signing ---------------------------------------------------------

    @staticmethod
    def canonical_path(path_or_url: str) -> str:
        """Return the signing path: ``/trade-api/v2`` prefixed, query stripped."""
        parts = urlsplit(path_or_url)
        path = parts.path or path_or_url
        if not path.startswith(API_PREFIX):
            path = API_PREFIX + "/" + path.lstrip("/")
        return path

    def _sign(self, message: bytes) -> bytes:
        if self._key is None:
            raise RuntimeError("cannot sign: signer is logged out")
        if self._kind == "ed25519":
            return self._key.sign(message)
        return self._key.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=hashes.SHA256().digest_size,
            ),
            hashes.SHA256(),
        )

    async def headers(self, method: str, path: str) -> dict[str, str]:
        ts_ms = str(int(time.time() * 1000))
        signing_path = self.canonical_path(path)
        message = f"{ts_ms}{method.upper()}{signing_path}".encode("utf-8")
        signature = base64.b64encode(self._sign(message)).decode("ascii")
        return {
            "KALSHI-ACCESS-KEY": self._key_id,
            "KALSHI-ACCESS-TIMESTAMP": ts_ms,
            "KALSHI-ACCESS-SIGNATURE": signature,
        }
