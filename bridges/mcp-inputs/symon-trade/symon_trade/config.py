"""Runtime configuration, loaded from environment (``.env`` supported).

This module persists NO secrets. Secret-bearing values (private key, OAuth
secret, bearer token) are read from the environment at process start and handed
straight to the auth layer, which keeps them in shreddable buffers.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

try:  # optional convenience; not required
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass

PROD_BASE = "https://api.elections.kalshi.com/trade-api/v2"
DEMO_BASE = "https://demo-api.kalshi.co/trade-api/v2"
DEFAULT_OPENAPI_URL = "https://docs.kalshi.com/openapi.yaml"


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    """All tunables. Construct with :meth:`load` to read from the environment."""

    environment: str = "prod"              # prod | demo
    base_url: str = PROD_BASE
    auth_mode: str = "api_key"             # api_key | oauth | bearer | none

    # --- API-key signing (always available, no registration) ---
    key_id: Optional[str] = None
    private_key_pem: Optional[str] = None
    private_key_path: Optional[str] = None

    # --- OAuth (requires a registered Kalshi OAuth client) ---
    oauth_client_id: Optional[str] = None
    oauth_client_secret: Optional[str] = None   # omit for public client + PKCE
    oauth_authorize_url: Optional[str] = None   # from your Kalshi OAuth app
    oauth_token_url: Optional[str] = None
    oauth_scopes: str = ""                       # space-separated, e.g. "read::mcp_portfolio"
    oauth_redirect_port: int = 8731

    # --- Bearer (paste an already-granted token) ---
    bearer_token: Optional[str] = None

    # --- Behaviour ---
    release_mode: str = "read_only"        # read_only (default, this release) | trading
    enable_writes: bool = False            # order/trade tools are OFF unless true (trading release only)
    handshake_mode: str = "warn"           # strict | warn | off
    openapi_url: str = DEFAULT_OPENAPI_URL
    request_timeout: float = 30.0
    http2: bool = True
    max_retries: int = 3
    user_agent: str = "symon-trade/0.1 (+https://symoneural.com)"

    @classmethod
    def load(cls) -> "Settings":
        env = os.getenv("SYMON_TRADE_ENV", "prod").lower()
        base = DEMO_BASE if env == "demo" else PROD_BASE
        base = os.getenv("KALSHI_BASE_URL", base)
        return cls(
            environment=env,
            base_url=base,
            auth_mode=os.getenv("SYMON_TRADE_AUTH_MODE", "api_key").lower(),
            key_id=os.getenv("KALSHI_API_KEY_ID"),
            private_key_pem=os.getenv("KALSHI_PRIVATE_KEY_PEM"),
            private_key_path=os.getenv("KALSHI_PRIVATE_KEY_PATH"),
            oauth_client_id=os.getenv("KALSHI_OAUTH_CLIENT_ID"),
            oauth_client_secret=os.getenv("KALSHI_OAUTH_CLIENT_SECRET"),
            oauth_authorize_url=os.getenv("KALSHI_OAUTH_AUTHORIZE_URL"),
            oauth_token_url=os.getenv("KALSHI_OAUTH_TOKEN_URL"),
            oauth_scopes=os.getenv("KALSHI_OAUTH_SCOPES", ""),
            oauth_redirect_port=int(os.getenv("KALSHI_OAUTH_REDIRECT_PORT", "8731")),
            bearer_token=os.getenv("KALSHI_BEARER_TOKEN"),
            release_mode=os.getenv("SYMON_TRADE_RELEASE", "read_only").strip().lower(),
            enable_writes=_bool("SYMON_TRADE_ENABLE_WRITES", False),
            handshake_mode=os.getenv("SYMON_TRADE_HANDSHAKE", "warn").lower(),
            openapi_url=os.getenv("KALSHI_OPENAPI_URL", DEFAULT_OPENAPI_URL),
            request_timeout=float(os.getenv("SYMON_TRADE_TIMEOUT", "30")),
            http2=_bool("SYMON_TRADE_HTTP2", True),
            max_retries=int(os.getenv("SYMON_TRADE_MAX_RETRIES", "3")),
            user_agent=os.getenv("SYMON_TRADE_USER_AGENT", cls.user_agent),
        )

    @property
    def signing_prefix(self) -> str:
        """Path portion of the base URL, e.g. ``/trade-api/v2`` (used for signing)."""
        return urlsplit(self.base_url).path or ""

    def redacted(self) -> dict:
        """Config safe to log/return: every secret is masked."""
        def mask(v: Optional[str]) -> Optional[str]:
            if not v:
                return v
            return f"set({len(v)} chars)"

        return {
            "environment": self.environment,
            "base_url": self.base_url,
            "auth_mode": self.auth_mode,
            "key_id": self.key_id,
            "private_key_pem": mask(self.private_key_pem),
            "private_key_path": self.private_key_path,
            "oauth_client_id": self.oauth_client_id,
            "oauth_client_secret": mask(self.oauth_client_secret),
            "oauth_authorize_url": self.oauth_authorize_url,
            "oauth_token_url": self.oauth_token_url,
            "oauth_scopes": self.oauth_scopes,
            "bearer_token": mask(self.bearer_token),
            "release_mode": self.release_mode,
            "enable_writes": self.enable_writes,
            "handshake_mode": self.handshake_mode,
            "http2": self.http2,
        }
